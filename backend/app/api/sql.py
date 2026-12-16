"""Local-only SQL gateway. Never give DuckDB a workspace path or a session credential."""

import base64
import json
import os
import re
import subprocess
import sys
import sysconfig
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from time import perf_counter

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.api.datasets import columns
from app.api.imports import import_store, owner_token, read_json, require_mutation
from app.exports.serializers import csv_artifact
from app.ingestion.validation import ImportErrorResponse
from app.profile import hosted
from app.storage.snapshots import Snapshot, SnapshotColumn, SnapshotRow

router = APIRouter(prefix="/sql")
TIMEOUT = 10
MAX_INPUT = 8 * 1024**2
WORKER = Path(__file__).resolve().parents[1] / "sql_worker.py"


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    request_id: str = Field(pattern="^[a-f0-9]{32}$")


class Query(Ticket):
    active: str
    versions: dict[str, str] = Field(max_length=8)
    sql: str = Field(min_length=1, max_length=8192, pattern=r"^[^\x00]+$")


@dataclass
class Job:
    ticket: str
    process: subprocess.Popen | None = None
    cancelled: bool = False


jobs: dict[str, Job] = {}
guard = Lock()


def stale():
    return ImportErrorResponse(
        409, "SQL_STALE", "The workspace changed. Reload SQL schema and run again."
    )


def state(store, token):
    store.sweep()
    owner = store.owned(token)
    if not owner.active:
        raise stale()
    manifests = {d.id: store.versions.manifest(d.path) for d in owner.datasets.values()}
    versions = {k: m.active_id for k, m in manifests.items()}
    return owner, manifests, owner.active.id, versions


def table_alias(name: str, key: str, keys: dict) -> str:
    stem = re.sub(r"(?i)\.(csv|json|xlsx?)$", "", name)
    ascii_name = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode()
    slug = re.sub("[^a-z0-9]+", "_", ascii_name.lower()).strip("_")[:40] or "dataset"
    length = 6
    while length < len(key) and any(
        other != key and other.startswith(key[:length]) for other in keys
    ):
        length += 1
    return f"d_{slug}_{key[:length]}"


def tables(store, owner, manifests):
    size = cells = 0
    result = []
    for key, m in manifests.items():
        item = owner.datasets[key]
        version = m.version(m.active_id)
        size += store.versions.size(item.path, version)
        cells += version.row_count * version.column_count
        if size > MAX_INPUT or cells > 500000:
            raise ImportErrorResponse(
                413,
                "SQL_INPUT",
                "SQL supports up to 8 MiB and 500,000 cells across current snapshots.",
            )
        schema = []
        for col in columns(m):
            schema.append(
                {
                    "name": col.name,
                    "logical_type": col.logical_type,
                    "type_evidence": {
                        "role": col.type_evidence.role if col.type_evidence else None
                    },
                    "missing_policy": col.missing_policy.model_dump()
                    if col.missing_policy
                    else None,
                }
            )
        result.append(
            {
                "id": key,
                "table": table_alias(item.name or m.summary.filename, key, manifests),
                "name": item.name or m.summary.filename,
                "version": version.number,
                "columns": schema,
                "data": (
                    item.path / "versions" / version.id / "snapshot.jsonl"
                ).read_text(encoding="utf8"),
            }
        )
    return result


def invoke(job, data):
    env = {
        k: os.environ[k] for k in ("SystemRoot", "WINDIR", "LANG") if k in os.environ
    }
    with guard:
        if job.cancelled:
            raise ImportErrorResponse(409, "SQL_CANCELLED", "Query cancelled.")
        # The Windows venv launcher spawns a second process. Target the actual
        # interpreter so kill(), wait() and memory measurements cover DuckDB.
        interpreter = (
            sys._base_executable if sys.platform == "win32" else sys.executable
        )
        process = subprocess.Popen(
            [interpreter, "-I", "-B", "-S", str(WORKER), sysconfig.get_path("platlib")],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        job.process = process
    with process:
        try:
            output, _ = process.communicate(data, timeout=TIMEOUT)
        except subprocess.TimeoutExpired as exc:
            process.kill()
            process.communicate()
            raise ImportErrorResponse(
                408,
                "SQL_TIMEOUT",
                "Query deadline reached. Reduce input or simplify the query.",
            ) from exc
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if job.cancelled:
        raise ImportErrorResponse(409, "SQL_CANCELLED", "Query cancelled.")
    if process.returncode or not output or len(output) > 2 * 1024**2:
        raise ImportErrorResponse(
            422, "SQL_LIMIT", "SQL worker stopped. Reduce query memory or result size."
        )
    result = json.loads(output)
    if "error" in result:
        raise ImportErrorResponse(422, "SQL_REJECTED", result["error"])
    return result


def download(result):
    snapshot = Snapshot(
        tuple(SnapshotColumn(str(i), n) for i, n in enumerate(result["columns"])),
        tuple(SnapshotRow(str(i), tuple(row)) for i, row in enumerate(result["rows"])),
    )
    return base64.b64encode(csv_artifact(snapshot, ",", True, False)).decode("ascii")


def execute(store, token, spec):
    start = perf_counter()
    job = Job(spec.request_id)
    with store.lock:
        owner, _, _, _ = state(store, token)
    with guard:
        if len(jobs) >= 2 or owner.id in jobs:
            raise ImportErrorResponse(
                429, "SQL_BUSY", "Another query is running. Try again shortly."
            )
        jobs[owner.id] = job
    try:
        sql = spec.sql if isinstance(spec, Query) else ""
        with store.lock:
            owner, manifests, active, versions = state(store, token)
            if sql and (spec.active != active or spec.versions != versions):
                raise stale()
            data = tables(store, owner, manifests)
        result = invoke(
            job, json.dumps({"tables": data, "sql": sql}, ensure_ascii=False).encode()
        )
        if sql:
            result["csv"] = download(result)
        with store.lock:
            _, _, current, latest = state(store, token)
            if active != current or latest != versions:
                raise stale()
            if job.cancelled:
                raise ImportErrorResponse(409, "SQL_CANCELLED", "Query cancelled.")
            if sql:
                owner.sql_history = [sql] + [q for q in owner.sql_history if q != sql][
                    :9
                ]
                owner.last_activity = store.clock()
            return {
                **result,
                "history": owner.sql_history,
                "active": active,
                "versions": versions,
                "elapsed_ms": round((perf_counter() - start) * 1000, 1),
            }
    finally:
        with guard:
            jobs.pop(owner.id, None)


async def submit(request, response, model):
    require_mutation(request)
    if hosted():
        raise ImportErrorResponse(403, "SQL_DISABLED", "SQL is local only.")
    response.headers["Cache-Control"] = "no-store"
    body = await read_json(request, model, cap=32768)
    return await run_in_threadpool(
        execute, import_store(request), owner_token(request), body
    )


@router.post("/schema")
async def schema(request: Request, response: Response):
    return await submit(request, response, Ticket)


@router.post("/run")
async def run(request: Request, response: Response):
    return await submit(request, response, Query)


@router.post("/cancel", status_code=204)
async def cancel(request: Request):
    require_mutation(request)
    body = await read_json(request, Ticket)
    store = import_store(request)
    with store.lock:
        store.sweep()
        owner = store.owned(owner_token(request))
    with guard:
        job = jobs.get(owner.id)
        if job and job.ticket == body.request_id:
            job.cancelled = True
            if job.process and job.process.poll() is None:
                job.process.kill()
