"""Acceptance flows spanning the public API and a generated replay process."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import BytesIO
from threading import Event

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from test_exploration import API, MUTATION, install
from test_exports import exports, run_bundle
from test_history import commit, history_path, navigate, review
from test_storage_sessions import token
from test_transformations import ENDPOINT, options, target

from app.api import analytics
from app.api import exports as export_api
from app.exports import replay
from app.main import create_app
from app.storage.snapshots import Snapshot, SnapshotColumn, SnapshotRow


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def fixture_bytes(kind):
    if kind == "csv":
        return b"amount;label\n5;north\n2;south\n8;north\n"
    if kind == "json":
        return b'[{"amount":5,"label":"north"},{"amount":2,"label":null},{"amount":8,"label":"north"}]'
    workbook = Workbook()
    workbook.active.title = "Ignore"
    workbook.active.append(["unused"])
    sheet = workbook.create_sheet("Orders")
    sheet.append(["amount", "label"])
    for row in [(5, "north"), (2, "south"), (8, "north")]:
        sheet.append(row)
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("kind", "settings"),
    [("csv", {"delimiter": ";"}), ("xlsx", {"sheet": "Orders"}), ("json", {})],
)
def test_acceptance_workspace_lifecycle(tmp_path, kind, settings):
    source = fixture_bytes(kind)
    with TestClient(create_app(tmp_path / "store")) as client:
        ok(client.post(f"{API}/sessions", headers=MUTATION))
        staged = ok(
            client.post(
                f"{API}/datasets/import/preview",
                headers=MUTATION,
                files={"file": (f"orders.{kind}", source)},
            )
        )
        if settings:
            staged = ok(
                client.patch(
                    f"{API}/datasets/import/preview/{staged['staged_import_id']}",
                    headers=MUTATION,
                    json=settings,
                )
            )
        original = ok(
            client.post(
                f"{API}/datasets/import/confirm",
                headers=MUTATION,
                json={
                    "staged_import_id": staged["staged_import_id"],
                    "revision": staged["revision"],
                    "replace": False,
                },
            )
        )
        route = f"{API}/datasets/{original['id']}"
        orig_params = {"version_id": target(original)["version_id"]}
        ok(client.get(f"{route}/profile", params=orig_params))
        ok(client.get(f"{route}/quality", params=orig_params))
        recommendations = ok(client.get(f"{route}/recommendations", params=orig_params))
        assert isinstance(recommendations["recommendations"], list)
        columns = {
            col["name"]: col["id"] for col in options(client, original)["columns"]
        }
        label = columns["label"]
        if kind == "json":
            assert any(
                item["family"] == "missing_values"
                for item in recommendations["recommendations"]
            )
            op, settings = "fill_missing", {"column_id": label, "method": "forward"}
        else:
            op, settings = "clean_text", {"column_id": label, "method": "upper"}
        discarded = review(client, original, op, settings)
        ok(
            client.post(
                f"{ENDPOINT}/discard",
                headers=MUTATION,
                json={
                    **target(original),
                    "preview_id": discarded["preview_id"],
                },
            ),
            204,
        )
        cleaned = commit(client, original, review(client, original, op, settings))
        renamed = commit(
            client,
            cleaned,
            review(
                client,
                cleaned,
                "rename_column",
                {
                    "column_id": label,
                    "new_name": "region",
                },
            ),
        )
        undone = ok(navigate(client, renamed, "undo"))
        redone = ok(navigate(client, undone, "redo"))
        assert target(redone) == target(renamed)
        undone = ok(navigate(client, redone, "undo"))
        branch = review(
            client,
            undone,
            "sort_rows",
            {
                "keys": [
                    {
                        "column_id": columns["amount"],
                        "direction": "asc",
                        "missing": "last",
                    }
                ],
            },
        )
        declined = client.post(
            f"{ENDPOINT}/apply",
            headers=MUTATION,
            json={
                **target(undone),
                "preview_id": branch["preview_id"],
            },
        )
        assert (
            declined.status_code == 409
            and declined.json()["error"]["code"] == "REDO_APPROVAL_REQUIRED"
        )
        active = commit(client, undone, branch, approve=True)
        active_params = {"version_id": target(active)["version_id"]}
        assert (
            client.get(f"{route}/analytics/summary", params=orig_params).status_code
            == 409
        )
        analytics_result = ok(
            client.get(f"{route}/analytics/summary", params=active_params)
        )
        assert (
            analytics_result["total_rows"] == 3
            and analytics_result["version_id"] == active_params["version_id"]
        )
        history = history_path(active)
        assert (
            client.get(
                f"{history}/versions/{target(renamed)['version_id']}"
            ).status_code
            == 404
        )
        inspected = ok(
            client.get(f"{history}/versions/{orig_params['version_id']}/rows")
        )
        assert inspected["total_rows"] == 3
        comparison = ok(
            client.get(
                f"{history}/comparison",
                params={
                    "before": orig_params["version_id"],
                    "after": active_params["version_id"],
                },
            )
        )
        assert comparison["changes"]["row_order_changed"]
        current = ok(client.get(f"{API}/sessions/current"))
        assert target(current["dataset"]) == target(active)
        for fmt in ["csv", "xlsx", "json"]:
            response = client.get(
                f"{exports(active)}/data", params={"format": fmt, **active_params}
            )
            assert response.status_code == 200 and response.content
        report = client.get(f"{exports(active)}/quality-report", params=active_params)
        assert report.status_code == 200 and "quality report" in report.text.lower()
        run_bundle(client, active, source, tmp_path / "branch-replay")
        restored = commit(
            client, active, review(client, active, "restore_original", {})
        )
        run_bundle(client, restored, source, tmp_path / "restore-replay")
        restored_back = ok(navigate(client, restored, "undo"))
        assert target(restored_back) == target(active)
        store = client.app.state.import_store
        directory = store.owners[token(client)].path
        ok(client.delete(f"{API}/sessions/current", headers=MUTATION), 204)
        assert not directory.exists()
        assert (
            client.get(f"{route}/analytics/summary", params=active_params).status_code
            == 401
        )


@pytest.mark.parametrize("failure", ["write", "publish", "existing"])
def test_replay_atomic_publication_recovers(tmp_path, monkeypatch, failure):
    snapshot = Snapshot(
        (SnapshotColumn("col", "amount"),), (SnapshotRow("row", (42,)),)
    )
    destination = tmp_path / "result.jsonl"
    original = b"keep this file"
    if failure == "existing":
        destination.write_bytes(original)

    def failed_encoding(_columns, _rows):
        yield b"partial snapshot"
        raise OSError("simulated write failure")

    def failed_link(temporary, output):
        assert temporary.read_bytes()
        assert not output.exists()
        raise OSError("simulated publication failure")

    with monkeypatch.context() as patch:
        if failure == "write":
            patch.setattr(replay, "encode_snapshot", failed_encoding)
        if failure == "publish":
            patch.setattr(replay, "link", failed_link)
        with pytest.raises(FileExistsError if failure == "existing" else OSError):
            replay.publish_snapshot(snapshot, destination)
    assert not list(tmp_path.glob(".refyn-replay-*"))
    if failure == "existing":
        assert destination.read_bytes() == original
    else:
        assert not destination.exists()
        replay.publish_snapshot(snapshot, destination)
        assert destination.read_bytes() == b"".join(
            replay.encode_snapshot(snapshot.columns, snapshot.rows)
        )


def test_independent_workspaces_share_bounded_read_slots(tmp_path, monkeypatch):
    app = create_app(tmp_path / "store")
    analytics_started, export_started, release = Event(), Event(), Event()
    distribution, serialize = analytics.distribution, export_api.csv_artifact

    def block(work, entered):
        def run(*args, **kwargs):
            entered.set()
            assert release.wait(10), "Timed out waiting for both reads"
            return work(*args, **kwargs)

        return run

    with TestClient(app) as first, closing(TestClient(app)) as second:
        for client in (first, second):
            ok(client.post(f"{API}/sessions", headers=MUTATION))
        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(install, first, "one.csv", b"amount\n5\n2\n8\n")
            two = pool.submit(install, second, "two.csv", b"amount\n11\n17\n")
            a, b = one.result(timeout=10), two.result(timeout=10)
            column = options(first, a)["columns"][0]["id"]
            path = f"{API}/datasets/{a['id']}/analytics/distribution"
            params = {"version_id": target(a)["version_id"], "column_id": column}
            assert second.get(path, params=params).status_code == 404
            monkeypatch.setattr(
                analytics, "distribution", block(distribution, analytics_started)
            )
            monkeypatch.setattr(
                export_api, "csv_artifact", block(serialize, export_started)
            )
            analysis = pool.submit(first.get, path, params=params)
            assert analytics_started.wait(10)
            exporting = pool.submit(
                second.get, f"{exports(b)}/data", params={"format": "csv"}
            )
            try:
                assert export_started.wait(10)
                busy = first.get(path, params=params)
                assert (
                    busy.status_code == 429
                    and busy.json()["error"]["code"] == "READ_BUSY"
                )
                ok(first.delete(f"{API}/sessions/current", headers=MUTATION), 204)
            finally:
                release.set()
            assert analysis.result(timeout=10).status_code == 401
            output = exporting.result(timeout=10)
            assert output.status_code == 200 and output.text.splitlines()[1:] == [
                "11",
                "17",
            ]
            ok(
                second.get(
                    f"{API}/datasets/{b['id']}/profile",
                    params={"version_id": target(b)["version_id"]},
                )
            )
