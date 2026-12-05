import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.ingestion.parsers import MISSING_FIELD
from app.ingestion.schemas import ConfirmImport, ImportOptions
from app.ingestion.validation import ImportErrorResponse, Limits
from app.main import create_app
from app.storage.files import StorageFiles
from app.storage.snapshots import (
    Snapshot,
    SnapshotColumn,
    SnapshotRow,
    encode_snapshot,
    from_frame,
    read_snapshot,
)

HEADERS = {"X-Refyn-Import": "1"}
API = "/api/v1"


class Clock:
    def __init__(self):
        self.now = datetime(2026, 1, 1, tzinfo=UTC)

    def __call__(self):
        return self.now

    def advance(self, **elapsed):
        self.now += timedelta(**elapsed)


@pytest.fixture
def env(tmp_path):
    clock = Clock()
    app = create_app(tmp_path / "workspace", clock=clock)
    with TestClient(app) as client:
        assert client.post(f"{API}/sessions", headers=HEADERS).status_code == 200
        yield client, clock, app.state.import_store


def token(client):
    return client.cookies.get("refyn_import")


def staged(client, name="orders.csv", data=b"id,amount\n001,2.50\n002,NA\n"):
    response = client.post(
        f"{API}/datasets/import/preview", headers=HEADERS, files={"file": (name, data)}
    )
    assert response.status_code == 200, response.text
    return response.json()


def approval(preview, *, replace=False):
    return ConfirmImport(
        staged_import_id=preview["staged_import_id"],
        revision=preview["revision"],
        replace=replace,
    )


def confirm(client, preview, *, replace=False):
    return client.post(
        f"{API}/datasets/import/confirm",
        headers=HEADERS,
        json=approval(preview, replace=replace).model_dump(),
    )


def test_snapshot_roundtrip_values_and_stable_identity(tmp_path):
    values = (
        np.int64(2),
        Decimal("123.4500"),
        None,
        np.bool_(True),
        "零 café ✨",
        "",
        MISSING_FIELD,
        "NA",
        "001",
        date(2025, 1, 1),
        datetime(2025, 1, 1, 12, 1, 2, 3, UTC),
        "03/04/2025",
        2**75,
        time(13, 0, fold=1),
        timedelta(days=-10, microseconds=4),
        -0.0,
        math.inf,
    )
    frame = pd.DataFrame(
        [[value] for value in values], columns=["same_mixed_column"], dtype=object
    )
    columns, records = from_frame(frame)
    rows = tuple(records)
    path = tmp_path / "snapshot.jsonl"
    path.write_bytes(b"".join(encode_snapshot(columns, rows)))
    result = read_snapshot(path)
    assert result.columns == columns
    assert tuple(row.id for row in result.rows) == tuple(row.id for row in rows)
    assert len({row.id for row in rows} | {columns[0].id}) == len(rows) + 1
    decoded = tuple(row.values[0] for row in result.rows)
    assert decoded == values
    assert type(decoded[0]) is int and type(decoded[3]) is bool
    assert decoded[1].as_tuple() == values[1].as_tuple()
    assert decoded[2] is None and decoded[6] is MISSING_FIELD
    assert type(decoded[9]) is date and type(decoded[10]) is datetime
    assert decoded[13].fold == 1
    assert math.copysign(1, decoded[15]) == -1


def test_version_publish_keeps_original_and_tracks_row_and_column_identity(env):
    client, _, store = env
    dataset = confirm(client, staged(client)).json()
    initial = dataset["initial_version_id"]
    assert dataset["original_version"] == dataset["active_version"]
    assert dataset["active_version"]["number"] == "V01"
    assert "row_ids" not in dataset and all(
        "id" not in column for column in dataset["columns"]
    )
    owner = store.owners[token(client)]
    source = owner.active.path / "source"
    binary = source.read_bytes()
    initial_path = owner.active.path / "versions" / initial / "snapshot.jsonl"
    original_bytes = initial_path.read_bytes()
    original = store.read_version(token(client), dataset["id"], initial)
    first, second = original.columns
    reordered = Snapshot(
        (SnapshotColumn(second.id, "renamed"), first),
        tuple(SnapshotRow(row.id, row.values[::-1]) for row in reversed(original.rows)),
    )
    version = store.create_version(
        token(client),
        dataset["id"],
        initial,
        reordered,
        operation="test_fixture",
        parameters={"explicit": True},
    )
    assert version.number == "V02"
    assert version.parent_version_id == initial
    assert store.read_version(token(client), dataset["id"]) == reordered
    assert store.read_version(token(client), dataset["id"], initial) == original
    assert initial_path.read_bytes() == original_bytes
    assert source.read_bytes() == binary
    metadata = client.get(f"{API}/datasets/{dataset['id']}").json()
    assert metadata["original_version"]["id"] == initial
    assert metadata["active_version"]["id"] == version.id
    assert (
        metadata["filename"] == "orders.csv"
        and metadata["options"] == dataset["options"]
    )
    with pytest.raises(FileExistsError):
        store.files.write(owner.id, initial_path, (b"no overwrite",))
    assert initial_path.read_bytes() == original_bytes


def test_cannot_read_foreign_dataset_or_version_even_with_valid_ids(env):
    client, _, store = env
    dataset = confirm(client, staged(client)).json()
    other = TestClient(client.app)
    other.post(f"{API}/sessions", headers=HEADERS)
    assert other.get(f"{API}/datasets/{dataset['id']}").status_code == 404
    with pytest.raises(ImportErrorResponse, match="dataset is unavailable"):
        store.read_version(token(other), dataset["id"], dataset["initial_version_id"])
    with pytest.raises(ImportErrorResponse, match="version is unavailable"):
        store.read_version(token(client), dataset["id"], "../../source")
    assert client.get(f"{API}/datasets/%2e%2e%5csource").status_code == 404


def test_passive_reads_do_not_prevent_idle_expiry_and_new_cookie_replaces_old(env):
    client, clock, store = env
    dataset = confirm(client, staged(client)).json()
    old = token(client)
    old_path = store.owners[old].path
    original = client.get(f"{API}/sessions/current").json()
    clock.advance(hours=1)
    assert client.get(f"{API}/health").status_code == 200
    assert client.get(f"{API}/datasets/{dataset['id']}").status_code == 200
    assert client.get(f"{API}/sessions/current").json() == original
    clock.advance(hours=1)
    assert client.get(f"{API}/sessions/current").json() == {
        "dataset": None,
        "session": None,
        "status": "expired",
    }
    assert not old_path.exists()
    assert (
        confirm(client, {"staged_import_id": "a" * 32, "revision": "b" * 32}).json()[
            "error"
        ]["code"]
        == "SESSION_EXPIRED"
    )
    renewed = client.post(f"{API}/sessions", headers=HEADERS)
    assert renewed.json()["status"] == "active" and renewed.json()["dataset"] is None
    assert token(client) != old
    assert "httponly" in renewed.headers["set-cookie"].lower()
    assert "samesite=strict" in renewed.headers["set-cookie"].lower()


def test_active_requests_renew_idle_but_absolute_is_fixed(env):
    client, clock, _ = env
    first = client.get(f"{API}/sessions/current").json()["session"]
    for _ in range(16):
        clock.advance(minutes=89)
        response = client.post(f"{API}/sessions", headers=HEADERS).json()
        assert (
            response["session"]["absolute_expires_at"] == first["absolute_expires_at"]
        )
    clock.advance(minutes=16)
    assert client.get(f"{API}/sessions/current").json()["status"] == "expired"


def test_preview_expiration_keeps_active_and_secure_end_clears_cookie(env):
    client, clock, store = env
    dataset = confirm(client, staged(client)).json()
    preview = staged(client, "replacement.csv")
    owner = store.owners[token(client)]
    pending_path = owner.stage.path
    clock.advance(minutes=15)
    assert confirm(client, preview, replace=True).status_code == 404
    assert not pending_path.exists()
    assert (
        client.get(f"{API}/sessions/current").json()["dataset"]["id"] == dataset["id"]
    )
    assert client.delete(f"{API}/sessions/current").status_code == 403
    assert (
        client.delete(
            f"{API}/sessions/current",
            headers={**HEADERS, "Sec-Fetch-Site": "cross-site"},
        ).status_code
        == 403
    )
    deleted = client.delete(f"{API}/sessions/current", headers=HEADERS)
    assert deleted.status_code == 204
    assert "Max-Age=0" in deleted.headers["set-cookie"]
    assert token(client) is None
    assert not owner.path.exists()
    assert client.get(f"{API}/sessions/current").json()["status"] == "none"


def test_secure_cookie_for_https_and_forced_proxy(env, monkeypatch):
    client, _, _ = env
    secured = TestClient(client.app, base_url="https://testserver")
    assert (
        "secure"
        in secured.post(f"{API}/sessions", headers=HEADERS)
        .headers["set-cookie"]
        .lower()
    )
    monkeypatch.setenv("REFYN_SECURE_COOKIE", "1")
    assert (
        "secure"
        in client.post(f"{API}/sessions", headers=HEADERS).headers["set-cookie"].lower()
    )


def test_concurrent_confirmation_publishes_once(env):
    client, _, store = env
    preview = staged(client)
    command = approval(preview)
    barrier = threading.Barrier(2)
    cookie = token(client)

    def apply(_):
        barrier.wait(timeout=5)
        return store.confirm(cookie, command)

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = executor.map(apply, range(2))
    assert first == second
    assert first.active_version.number == "V01"
    assert len(list(store.owners[cookie].path.glob("import-*/dataset.json"))) == 1


def test_version_change_makes_confirmable_replacement_stale(env):
    client, _, store = env
    initial = confirm(client, staged(client)).json()
    replacement = staged(client, "replacement.csv")
    original = store.read_version(token(client), initial["id"])
    version = store.create_version(
        token(client),
        initial["id"],
        initial["initial_version_id"],
        original,
        operation="fixture",
        parameters={},
    )
    failed = confirm(client, replacement, replace=True)
    assert failed.status_code == 409
    assert failed.json()["error"]["code"] == "STALE_IMPORT"
    assert store.current(token(client)).dataset.active_version.id == version.id


def test_failed_publication_keeps_preview_and_active_versions(env, monkeypatch):
    client, _, store = env
    installed = confirm(client, staged(client)).json()
    replacement = staged(client, "replacement.csv")
    owner = store.owners[token(client)]
    original_dir = owner.active.path
    original = store.read_version(token(client), installed["id"])
    real_replace = os.replace

    def fail_manifest(source, target):
        if target.name == "dataset.json":
            raise OSError("test write failure")
        real_replace(source, target)

    with monkeypatch.context() as changes:
        changes.setattr(os, "replace", fail_manifest)
        response = confirm(client, replacement, replace=True)
        assert response.status_code == 500 and "test write failure" not in response.text
        assert owner.stage is not None and owner.active.path == original_dir
        with pytest.raises(OSError):
            store.create_version(
                token(client),
                installed["id"],
                installed["initial_version_id"],
                original,
                operation="fixture",
                parameters={},
            )
    assert len(list((original_dir / "versions").iterdir())) == 1
    assert store.current(token(client)).dataset.active_version.number == "V01"
    assert not list(owner.path.rglob(".write-*"))
    assert confirm(client, replacement, replace=True).status_code == 200
    assert not original_dir.exists()


def test_filesystem_quotas_include_candidates_and_cleanup_releases_bytes(tmp_path):
    limits = Limits(session_bytes=20, storage_bytes=30)
    files = StorageFiles(tmp_path, limits)
    first = tmp_path / "first"
    files.write("first", first, (b"x" * 15,))
    with pytest.raises(ImportErrorResponse) as session_limit:
        files.write("first", tmp_path / "failed", (b"a" * 3, b"a" * 3))
    assert session_limit.value.code == "SESSION_STORAGE_LIMIT"
    assert files.total == 15 and not (tmp_path / "failed").exists()
    with pytest.raises(ImportErrorResponse) as global_limit:
        files.write("second", tmp_path / "failed", (b"a" * 16,))
    assert global_limit.value.code == "APP_STORAGE_LIMIT"
    files.remove(first)
    assert files.total == 0
    files.write("second", tmp_path / "success", (b"a" * 16,))


def test_version_session_and_pending_limits_reject_without_eviction(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("REFYN_MAX_VERSIONS", "1")
    monkeypatch.setenv("REFYN_MAX_IMPORT_CLIENTS", "2")
    monkeypatch.setenv("REFYN_MAX_PENDING_PREVIEWS", "1")
    app = create_app(tmp_path / "workspaces")
    with TestClient(app) as client:
        client.post(f"{API}/sessions", headers=HEADERS)
        other = TestClient(app)
        other.post(f"{API}/sessions", headers=HEADERS)
        assert (
            TestClient(app)
            .post(f"{API}/sessions", headers=HEADERS)
            .json()["error"]["code"]
            == "SESSION_LIMIT"
        )
        preview = staged(client)
        response = other.post(f"{API}/datasets/samples/retail-sales", headers=HEADERS)
        assert (
            response.status_code == 429
            and response.json()["error"]["code"] == "PREVIEW_LIMIT"
        )
        dataset = confirm(client, preview).json()
        store = app.state.import_store
        original = store.read_version(token(client), dataset["id"])
        with pytest.raises(ImportErrorResponse) as failure:
            store.create_version(
                token(client),
                dataset["id"],
                dataset["initial_version_id"],
                original,
                operation="fixture",
                parameters={},
            )
        assert failure.value.code == "VERSION_LIMIT"
        assert store.read_version(token(client), dataset["id"]) == original


def test_end_during_inflight_write_defers_physical_cleanup(tmp_path, monkeypatch):
    app = create_app(tmp_path / "workspaces")
    with TestClient(app) as client:
        client.post(f"{API}/sessions", headers=HEADERS)
        store = app.state.import_store
        cookie = token(client)
        owner = store.owners[cookie]
        entered = threading.Event()
        resume = threading.Event()
        real_write = store.files.write

        def block(owner_id, path, blocks, **options):
            if path.name == "source":
                entered.set()
                assert resume.wait(5)
            real_write(owner_id, path, blocks, **options)

        monkeypatch.setattr(store.files, "write", block)
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                store.stage, cookie, "x.csv", b"a\n1\n", ImportOptions()
            )
            try:
                assert entered.wait(5)
                store.end(cookie)
                assert owner.path.exists()
                assert store.current(cookie).status == "expired"
            finally:
                resume.set()
            with pytest.raises(ImportErrorResponse, match="expired"):
                future.result(timeout=5)
    assert not owner.path.exists()


def test_startup_only_removes_managed_orphans_and_old_cookie_is_rejected(tmp_path):
    root = tmp_path / "workspaces"
    orphan = root / ("workspace-" + "0" * 32)
    abandoned = orphan / ".write-abandoned"
    orphan.mkdir(parents=True)
    abandoned.write_bytes(b"temporary")
    keep = root / "workspace-personal"
    keep.mkdir()
    marker = keep / "example.txt"
    marker.write_bytes(b"unrelated")
    with TestClient(create_app(root)) as client:
        client.post(f"{API}/sessions", headers=HEADERS)
        previous = token(client)
        assert not orphan.exists()
        assert marker.read_bytes() == b"unrelated"
        assert (
            confirm(client, staged(client, "../outside.csv")).json()["filename"]
            == "outside.csv"
        )
        assert not (tmp_path / "outside.csv").exists()
    with TestClient(create_app(root)) as fresh:
        fresh.cookies.set("refyn_import", previous, path="/api/v1")
        assert fresh.get(f"{API}/sessions/current").json()["status"] == "expired"
        assert marker.exists()
