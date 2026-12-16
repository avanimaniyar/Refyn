"""Bounded, deterministic local ASGI benchmark for Refyn."""

import argparse
import csv
import ctypes
import json
import os
import platform
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, local
from time import perf_counter_ns

from app.exports.serializers import max_xlsx_cells
from app.main import create_app
from fastapi.testclient import TestClient

API = "/api/v1"
APPROVE = {"X-Refyn-Import": "1"}


def ms(ticks):
    return round(ticks / 1_000_000, 3)


class ObservedLock:
    """Measure outer lock acquisitions only, including both store and file users."""

    def __init__(self, lock):
        self.lock = lock
        self.samples = []
        self.thread = local()

    def __enter__(self):
        start = perf_counter_ns()
        self.lock.acquire()
        if not getattr(self.thread, "depth", 0):
            self.thread.timing = (start, perf_counter_ns())
            self.thread.depth = 0
        self.thread.depth += 1

    def __exit__(self, *_):
        self.thread.depth -= 1
        try:
            if not self.thread.depth:
                start, acquired = self.thread.timing
                self.samples.append((acquired - start, perf_counter_ns() - acquired))
        finally:
            self.lock.release()

    def metrics(self, start):
        samples = self.samples[start:]
        return {
            "outer_acquisitions": len(samples),
            "max_wait_ms": ms(max((wait for wait, _ in samples), default=0)),
            "max_hold_ms": ms(max((hold for _, hold in samples), default=0)),
        }


def peak_bytes():
    if os.name == "nt":
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                *[
                    (field, ctypes.c_size_t)
                    for field in (
                        "PeakWorkingSetSize",
                        "WorkingSetSize",
                        "QuotaPeakPagedPoolUsage",
                        "QuotaPagedPoolUsage",
                        "QuotaPeakNonPagedPoolUsage",
                        "QuotaNonPagedPoolUsage",
                        "PagefileUsage",
                        "PeakPagefileUsage",
                    )
                ],
            ]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        query = kernel.K32GetProcessMemoryInfo
        query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        query.restype = wintypes.BOOL
        if not query(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return counters.PeakWorkingSetSize

    import resource

    units = 1 if platform.system() == "Darwin" else 1024
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * units


def fixture(rows):
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["region", *[f"value{i}" for i in range(1, 8)]])
    for index in range(rows):
        writer.writerow(
            [
                ["north", "south", "west"][index % 3],
                *[(index * (i + 11) + index // 23) % (501 + i) for i in range(1, 8)],
            ]
        )
    return output.getvalue().encode()


def run(directory, source):
    app = create_app(directory)
    samples = {}

    def measure(name, request, allowed=(200,)):
        start = perf_counter_ns()
        response = request()
        info = {
            "ms": ms(perf_counter_ns() - start),
            "status": response.status_code,
            "response_bytes": len(response.content),
            "accounted_bytes": store.files.total,
        }
        if response.status_code >= 400:
            info["error"] = response.json()["error"]["code"]
        samples[name] = info
        if response.status_code not in allowed:
            raise RuntimeError(f"{name}: {info}")
        return response

    def import_data(client, tag):
        measure(
            f"{tag}_session", lambda: client.post(f"{API}/sessions", headers=APPROVE)
        )
        staged = measure(
            f"{tag}_import_preview",
            lambda: client.post(
                f"{API}/datasets/import/preview",
                headers=APPROVE,
                files={"file": ("synthetic.csv", source)},
            ),
        ).json()
        return measure(
            f"{tag}_import_confirm",
            lambda: client.post(
                f"{API}/datasets/import/confirm",
                headers=APPROVE,
                json={
                    "staged_import_id": staged["staged_import_id"],
                    "revision": staged["revision"],
                    "replace": False,
                },
            ),
        ).json()

    with TestClient(app) as first, closing(TestClient(app)) as second:
        store = app.state.import_store
        lock = ObservedLock(store.lock)
        store.lock = store.files.lock = lock
        a, b = import_data(first, "a"), import_data(second, "b")

        def path(dataset, tail):
            return f"{API}/datasets/{dataset['id']}/{tail}"

        def version(dataset):
            return dataset["active_version"]["id"]

        def target(dataset):
            return {"dataset_id": dataset["id"], "version_id": version(dataset)}

        def get(client, dataset, tail, **params):
            return client.get(
                path(dataset, tail), params={"version_id": version(dataset), **params}
            )

        def preview(client, dataset, operation, parameters):
            return client.post(
                f"{API}/transformations/preview",
                headers=APPROVE,
                json={
                    **target(dataset),
                    "operation": operation,
                    "parameters": parameters,
                },
            )

        def apply(client, dataset, candidate):
            return client.post(
                f"{API}/transformations/apply",
                headers=APPROVE,
                json={
                    **target(dataset),
                    "preview_id": candidate["preview_id"],
                },
            )

        for label in ["cold", "cached"]:
            measure(f"profile_{label}", lambda: get(first, a, "profile"))
            measure(f"quality_{label}", lambda: get(first, a, "quality"))
        # Use the operation catalogue for the stable column identities.
        columns = first.get(
            f"{API}/transformations/operations", params=target(a)
        ).json()["columns"]
        numeric = [
            column["id"] for column in columns if column["name"].startswith("value")
        ]
        region = next(column["id"] for column in columns if column["name"] == "region")
        cleaned = measure(
            "clean_preview",
            lambda: preview(
                first,
                a,
                "clean_text",
                {
                    "column_id": region,
                    "method": "upper",
                },
            ),
        ).json()
        a = measure("clean_apply", lambda: apply(first, a, cleaned)).json()["dataset"]
        for operation, parameters in [
            (
                "filter_rows",
                {
                    "action": "keep",
                    "combine": "and",
                    "conditions": [
                        {
                            "column_id": numeric[0],
                            "operator": "greater_than",
                            "value": "100",
                        },
                    ],
                },
            ),
            (
                "sort_rows",
                {
                    "keys": [
                        {"column_id": numeric[0], "direction": "asc", "missing": "last"}
                    ]
                },
            ),
        ]:
            reviewed = measure(
                operation,
                lambda op=operation, params=parameters: preview(first, a, op, params),
            ).json()
            measure(
                f"{operation}_discard",
                lambda candidate=reviewed: first.post(
                    f"{API}/transformations/discard",
                    headers=APPROVE,
                    json={**target(a), "preview_id": candidate["preview_id"]},
                ),
                allowed=(204,),
            )
        for name, params in [
            ("correlation", {"column_ids": numeric}),
            ("sensitivity", {"x": numeric[0], "y": numeric[1]}),
            ("missingness", {"column": region, "measure": numeric[1]}),
            ("scatter", {"x": numeric[0], "y": numeric[1], "limit": 1000}),
        ]:
            before = len(lock.samples)
            measure(
                name,
                lambda route=name, query=params: get(
                    first, a, f"analytics/{route}", **query
                ),
            )
            samples[name]["lock"] = lock.metrics(before)
        for fmt in ["csv", "json", "xlsx"]:
            cells = (a["active_version"]["row_count"] + 1) * a["active_version"][
                "column_count"
            ]
            allowed = (413,) if fmt == "xlsx" and cells > max_xlsx_cells() else (200,)
            measure(
                f"export_{fmt}",
                lambda file_format=fmt: get(
                    first, a, "exports/data", format=file_format
                ),
                allowed,
            )
        measure("export_report", lambda: get(first, a, "exports/quality-report"))
        b_region = second.get(
            f"{API}/transformations/operations", params=target(b)
        ).json()["columns"][0]["id"]
        b_candidate = preview(
            second, b, "rename_column", {"column_id": b_region, "new_name": "location"}
        ).json()
        barrier = Barrier(3, timeout=10)

        def parallel(name, request, allowed=(200,)):
            barrier.wait()
            return measure(name, request, allowed)

        before = len(lock.samples)
        with ThreadPoolExecutor(max_workers=3) as pool:
            tasks = [
                pool.submit(
                    parallel,
                    "concurrent_correlation",
                    lambda: get(first, a, "analytics/correlation", column_ids=numeric),
                    (200, 429),
                ),
                pool.submit(
                    parallel,
                    "concurrent_export",
                    lambda: get(first, a, "exports/data", format="csv"),
                    (200, 429),
                ),
                pool.submit(
                    parallel, "concurrent_apply", lambda: apply(second, b, b_candidate)
                ),
            ]
            for task in tasks:
                task.result(timeout=45)
        accounted = store.files.total
        concurrent_lock = lock.metrics(before)
        for client in [first, second]:
            response = client.delete(f"{API}/sessions/current", headers=APPROVE)
            response.raise_for_status()
        return {
            "requests": samples,
            "concurrent_lock": concurrent_lock,
            "accounted_bytes": accounted,
            "accounted_after_end": store.files.total,
            "process_peak_bytes": peak_bytes(),
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rows", type=int, choices=[1000, 10000, 40000], default=10000)
    parser.add_argument("--runs", type=int, choices=range(1, 6), default=3)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    payload = fixture(args.rows)
    report = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "logical_cpus": os.cpu_count(),
        "rows": args.rows,
        "columns": 8,
        "input_bytes": len(payload),
        "runs": [],
    }
    for _ in range(args.runs):
        with TemporaryDirectory(dir=args.output.parent, prefix="bench-") as directory:
            report["runs"].append(run(Path(directory), payload))
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
