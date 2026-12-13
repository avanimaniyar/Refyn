import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from test_exploration import API, MUTATION, install, query
from test_storage_sessions import Clock, token

from app.exploration.schemas import ExplorerColumn
from app.exploration.values import exact_row
from app.ingestion.parsers import MISSING_FIELD
from app.main import create_app
from app.storage.snapshots import Snapshot, SnapshotColumn, SnapshotRow, read_snapshot
from app.storage.versions import VersionRecord
from app.transformations.comparison import EXAMPLES, compare

ENDPOINT = f"{API}/transformations"


@pytest.fixture
def env(tmp_path):
    clock = Clock()
    with TestClient(create_app(tmp_path / "workspace", clock=clock)) as client:
        assert client.post(f"{API}/sessions", headers=MUTATION).status_code == 200
        yield client, clock, client.app.state.import_store


def target(dataset):
    return {"dataset_id": dataset["id"], "version_id": dataset["active_version"]["id"]}


def options(client, dataset):
    response = client.get(f"{ENDPOINT}/operations", params=target(dataset))
    assert response.status_code == 200, response.text
    return response.json()


def request_preview(client, dataset, column, name):
    return client.post(
        f"{ENDPOINT}/preview",
        headers=MUTATION,
        json={
            **target(dataset),
            "operation": "rename_column",
            "parameters": {"column_id": column, "new_name": name},
        },
    )


def preview(client, dataset, name="renamed", index=0):
    column = options(client, dataset)["columns"][index]["id"]
    response = request_preview(client, dataset, column, name)
    assert response.status_code == 200, response.text
    return response.json()


def action(client, dataset, reviewed, operation="apply"):
    return client.post(
        f"{ENDPOINT}/{operation}",
        headers=MUTATION,
        json={**target(dataset), "preview_id": reviewed["preview_id"]},
    )


def current(client, dataset):
    response = client.get(f"{ENDPOINT}/preview", params=target(dataset))
    assert response.status_code == 200, response.text
    return response.json()


def error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


def test_registry_parameters_and_ownership(env):
    client, _, _ = env
    dataset = install(client, "labels.csv", b"account_id,amount\n001,2\n")
    catalog = options(client, dataset)
    assert [
        item["id"] for item in catalog["operations"] if item["category"] == "transform"
    ] == [
        "rename_column",
        "drop_columns",
        "select_columns",
        "reorder_columns",
        "filter_rows",
        "sort_rows",
        "derive_column",
    ]
    operation = catalog["operations"][0]
    assert operation["effects"] == ["columns"]
    assert operation["parameter_schema"]["additionalProperties"] is False
    key = catalog["columns"][0]["id"]
    error(
        request_preview(client, dataset, key, " amount "), 422, "DUPLICATE_COLUMN_NAME"
    )
    for name in ("", " ", "bad\nname"):
        error(request_preview(client, dataset, key, name), 422, "INVALID_COLUMN_NAME")
    for name in (1, "a" * 129):
        error(request_preview(client, dataset, key, name), 422, "INVALID_PARAMETERS")
    error(request_preview(client, dataset, "a" * 32, "new"), 422, "INVALID_TARGET")
    body = {**target(dataset), "operation": "unknown", "parameters": {}}
    error(client.post(f"{ENDPOINT}/preview", json=body), 403, "ORIGIN_REQUIRED")
    error(
        client.post(f"{ENDPOINT}/preview", json=body, headers=MUTATION),
        422,
        "UNKNOWN_OPERATION",
    )
    body.update(
        operation="rename_column",
        parameters={"column_id": key, "new_name": "new", "extra": 42},
    )
    error(
        client.post(f"{ENDPOINT}/preview", json=body, headers=MUTATION),
        422,
        "INVALID_PARAMETERS",
    )
    assert current(client, dataset) is None


def test_preview_discard_noop_and_replace(env):
    client, _, store = env
    dataset = install(client, "values.csv", b"field,other\n003,NA\n")
    owner = store.owners[token(client)]
    first = preview(client, dataset, "First")
    assert first["candidate"] == {"rows": 1, "columns": 2}
    assert (
        first["changes"]["renamed_columns"] == first["changes"]["affected_columns"] == 1
    )
    assert first["changes"]["modified_cells"] == first["changes"]["affected_rows"] == 0
    assert first["examples"][0]["before"]["text"] == "field"
    assert first["examples"][0]["after"]["text"] == "First"
    assert current(client, dataset) == first
    stored = owner.transformation.snapshot
    assert read_snapshot(stored).columns[0].name == "First"
    assert store.read_version(token(client), dataset["id"]).columns[0].name == "field"
    error(
        request_preview(client, dataset, first["parameters"]["column_id"], "other"),
        422,
        "DUPLICATE_COLUMN_NAME",
    )
    assert current(client, dataset) == first
    second = preview(client, dataset, "Second")
    assert not stored.exists()
    error(action(client, dataset, first), 409, "PREVIEW_REPLACED")
    for _ in range(2):
        assert action(client, dataset, second, "discard").status_code == 204
    error(action(client, dataset, second), 409, "PREVIEW_DISCARDED")
    unchanged = preview(client, dataset, "field")
    assert not unchanged["has_changes"] and not unchanged["examples"]
    assert owner.transformation.snapshot is None
    error(action(client, dataset, unchanged), 409, "NO_CHANGES")
    assert store.current(token(client)).dataset.active_version.number == "V01"


def test_apply_publishes_reviewed_bytes_and_history(env):
    client, _, store = env
    original = b'[{"shipment":"001","amount":2.500,"choice":true,"check":null},{"shipment":"009","amount":1,"choice":"yes"},{"shipment":"010","amount":null,"choice":false,"check":"NA"},{"shipment":"011","choice":false,"check":""}]'
    dataset = install(client, "mixed.json", original)
    dataset_id = dataset["id"]
    owner = store.owners[token(client)]
    path = owner.active.path
    original_path = path / "versions" / target(dataset)["version_id"] / "snapshot.jsonl"
    original_snapshot = original_path.read_bytes()
    base = query(client, dataset).json()
    url = f"{API}/datasets/{dataset_id}"
    old_params = {"version_id": target(dataset)["version_id"]}
    original_quality = client.get(f"{url}/quality", params=old_params).json()
    before_schema = client.get(f"{url}/profile", params=old_params).json()[
        "column_summaries"
    ]

    reviewed = preview(client, dataset, "amount_code", index=1)
    candidate_path = owner.transformation.snapshot
    candidate_bytes = candidate_path.read_bytes()
    extra = {
        **target(dataset),
        "preview_id": reviewed["preview_id"],
        "parameters": {"new_name": "forged"},
    }
    error(
        client.post(f"{ENDPOINT}/apply", headers=MUTATION, json=extra),
        422,
        "INVALID_REQUEST",
    )
    response = action(client, dataset, reviewed)
    assert response.status_code == 200, response.text
    updated = response.json()["dataset"]
    assert updated["active_version"]["number"] == "V02"
    assert updated["original_version"] == dataset["original_version"]
    assert not candidate_path.exists()
    assert (path / "source").read_bytes() == original
    assert original_path.read_bytes() == original_snapshot
    destination = path / "versions" / target(updated)["version_id"]
    assert (destination / "snapshot.jsonl").read_bytes() == candidate_bytes
    old = store.read_version(token(client), dataset_id, target(dataset)["version_id"])
    new = store.read_version(token(client), dataset_id)
    assert [col.id for col in old.columns] == [col.id for col in new.columns]
    assert [(row.id, exact_row(row.values)) for row in old.rows] == [
        (row.id, exact_row(row.values)) for row in new.rows
    ]
    assert new.rows[0].values[1] == Decimal("2.500")
    assert new.rows[1].values[3] is MISSING_FIELD
    assert new.rows[0].values[3] is None
    assert new.rows[3].values[3] == ""
    assert query(client, updated).json()["rows"] == base["rows"]
    assert query(client, updated).json()["columns"][1]["name"] == "amount_code"
    error(query(client, dataset), 409, "STALE_VERSION")
    new_params = {"version_id": target(updated)["version_id"]}
    after_schema = client.get(f"{url}/profile", params=new_params).json()[
        "column_summaries"
    ]
    assert after_schema[1] == {**before_schema[1], "name": "amount_code"}
    quality = client.get(f"{url}/quality", params=new_params).json()
    assert quality["columns"][1]["name"] == "amount_code"
    assert quality["score"] == original_quality["score"]
    assert quality["version_id"] == new_params["version_id"]
    history = VersionRecord.model_validate_json(
        (destination / "version.json").read_bytes()
    )
    assert history.operation == "rename_column"
    assert history.parameters == reviewed["parameters"]
    assert history.transformation is not None
    assert history.transformation.schema_version == 1
    assert history.transformation.input_version_id == old_params["version_id"]
    assert history.transformation.output_version_id == new_params["version_id"]
    assert history.transformation.targets[0]["before_name"] == "amount"
    assert history.transformation.targets[0]["after_name"] == "amount_code"
    assert history.transformation.changes["modified_cells"] == 0
    assert history.transformation.applied_at == history.version.created_at
    error(action(client, dataset, reviewed), 409, "PREVIEW_CONSUMED")
    assert len(store.versions.manifest(path).versions) == 2


def test_preview_expiry_foreign_version_replacement_and_termination(env):
    client, clock, store = env
    dataset = install(client, "first.csv", b"a\n2\n")
    first = preview(client, dataset)
    owner = store.owners[token(client)]
    file = owner.transformation.snapshot
    foreign = TestClient(client.app)
    error(action(foreign, dataset, first), 401, "SESSION_REQUIRED")
    foreign.post(f"{API}/sessions", headers=MUTATION)
    error(action(foreign, dataset, first), 404, "DATASET_NOT_FOUND")
    clock.advance(minutes=15)
    error(action(client, dataset, first), 409, "PREVIEW_EXPIRED")
    assert current(client, dataset) is None and not file.exists()

    second = preview(client, dataset)
    initial = target(dataset)["version_id"]
    visible = store.read_version(token(client), dataset["id"])
    made = store.create_version(
        token(client),
        dataset["id"],
        initial,
        visible,
        operation="fixture",
        parameters={},
    )
    updated = {**dataset, "active_version": made.model_dump(mode="json")}
    error(action(client, dataset, second), 409, "STALE_VERSION")
    assert current(client, updated) is None

    third = preview(client, updated)
    old_path = owner.transformation.snapshot
    replacement = install(client, "replacement.csv", b"new\n4\n", replace=True)
    error(action(client, updated, third), 404, "DATASET_NOT_FOUND")
    assert not old_path.exists()
    fourth = preview(client, replacement)
    path = owner.path
    cookie = token(client)
    assert client.delete(f"{API}/sessions/current", headers=MUTATION).status_code == 204
    assert not path.exists()
    client.cookies.set("refyn_import", cookie)
    error(action(client, replacement, fourth), 401, "SESSION_EXPIRED")


@pytest.mark.parametrize(
    ("limit", "code"),
    [
        ("session", "SESSION_STORAGE_LIMIT"),
        ("global", "APP_STORAGE_LIMIT"),
        ("snapshot", "SNAPSHOT_LIMIT"),
    ],
)
def test_candidate_quotas_cleanup(env, limit, code):
    client, _, store = env
    dataset = install(client, "data.csv", b"amount\n1\n2\n")
    column = options(client, dataset)["columns"][0]["id"]
    owner = store.owners[token(client)]
    before = store.files.total
    overrides = {
        "session": {"session_bytes": store.files.usage[owner.id] + 32},
        "global": {"storage_bytes": before + 32},
        "snapshot": {"snapshot": 32},
    }
    store.files.limits = replace(store.limits, **overrides[limit])
    error(request_preview(client, dataset, column, "new name"), 413, code)
    assert store.files.total == before
    assert not list(owner.path.glob("candidate-*"))
    assert current(client, dataset) is None


def test_apply_failure_restores_candidate_and_retries(env, monkeypatch):
    client, _, store = env
    dataset = install(client, "one.csv", b"a\n1\n")
    reviewed = preview(client, dataset)
    owner = store.owners[token(client)]
    manifest_path = owner.active.path / "dataset.json"
    previous = manifest_path.read_bytes()
    candidate_path = owner.transformation.snapshot
    candidate_bytes = candidate_path.read_bytes()
    usage = store.files.total

    def fail(*_args):
        raise OSError("fixture")

    with monkeypatch.context() as patch:
        patch.setattr(store.versions, "publish", fail)
        error(action(client, dataset, reviewed), 500, "STORAGE_UNAVAILABLE")
    assert manifest_path.read_bytes() == previous
    assert candidate_path.read_bytes() == candidate_bytes
    assert len(list((owner.active.path / "versions").iterdir())) == 1
    assert store.files.total == usage
    assert action(client, dataset, reviewed).status_code == 200


def test_candidate_integrity_and_version_quota(env):
    client, _, store = env
    dataset = install(client, "data.csv", b"col\n1\n")
    reviewed = preview(client, dataset)
    owner = store.owners[token(client)]
    snapshot = owner.transformation.snapshot
    snapshot.write_bytes(snapshot.read_bytes().replace(b"renamed", b"changed"))
    error(action(client, dataset, reviewed), 409, "CANDIDATE_INVALID")
    assert not snapshot.exists()
    reviewed = preview(client, dataset)
    store.files.limits = replace(store.limits, versions=1)
    error(action(client, dataset, reviewed), 413, "VERSION_LIMIT")
    assert store.current(token(client)).dataset.active_version.number == "V01"


def test_concurrent_apply_commits_exactly_once(env):
    client, _, store = env
    dataset = install(client, "data.csv", b"key\n001\n")
    reviewed = preview(client, dataset)
    barrier = threading.Barrier(2)

    def attempt():
        barrier.wait(timeout=5)
        return action(client, dataset, reviewed)

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = [pool.submit(attempt) for _ in range(2)]
        results = sorted(
            (item.result(timeout=10) for item in responses), key=lambda r: r.status_code
        )
    assert results[0].status_code == 200
    error(results[1], 409, "PREVIEW_CONSUMED")
    owner = store.owners[token(client)]
    assert len(store.versions.manifest(owner.active.path).versions) == 2


def test_comparison_tracks_identity_and_exact_values():
    columns = tuple(SnapshotColumn(key, key) for key in ("a", "b", "c"))
    before = Snapshot(
        columns,
        (
            SnapshotRow("1", (MISSING_FIELD, "x", 1)),
            SnapshotRow("2", (None, "NA", 2)),
            SnapshotRow("3", ("", "", 3)),
            SnapshotRow("4", ("NA", "y", 4)),
        ),
    )
    after = Snapshot(
        (columns[1], SnapshotColumn("a", "renamed"), SnapshotColumn("d", "new")),
        (
            SnapshotRow("3", ("", "", 3)),
            SnapshotRow("2", ("NA", "", 2)),
            SnapshotRow("1", ("x", None, 1)),
            SnapshotRow("5", ("z", "NA", 4)),
        ),
    )

    def typed(snapshot, kind):
        return [
            ExplorerColumn(
                id=col.id,
                name=col.name,
                logical_type=kind if col.id == "a" else "text",
                storage_dtype="object",
            )
            for col in snapshot.columns
        ]

    result, examples = compare(
        before, after, typed(before, "mixed"), typed(after, "text")
    )
    assert (result.added_rows, result.removed_rows, result.affected_rows) == (1, 1, 5)
    assert (result.added_columns, result.removed_columns, result.affected_columns) == (
        1,
        1,
        4,
    )
    assert (result.renamed_columns, result.changed_types, result.modified_cells) == (
        1,
        1,
        2,
    )
    assert result.row_order_changed and result.column_order_changed
    assert [
        (item.before.kind, item.after.kind) for item in examples if item.kind == "cell"
    ] == [("absent", "null"), ("null", "empty")]
    assert {item.kind for item in examples} >= {
        "row_order",
        "column_order",
        "row_removed",
        "column_renamed",
    }

    many = Snapshot(
        columns, tuple(SnapshotRow(str(i), (None, None, None)) for i in range(30))
    )
    changed = Snapshot(
        columns, tuple(SnapshotRow(row.id, (1, None, None)) for row in many.rows)
    )
    counts, evidence = compare(
        many, changed, typed(many, "mixed"), typed(changed, "mixed")
    )
    assert counts.modified_cells == 30
    assert len(evidence) == EXAMPLES


def test_rename_preserves_inferred_csv_type(env):
    client, _, _ = env
    dataset = install(client, "amounts.csv", b"amount\n1.30\n3.50\n")
    reviewed = preview(client, dataset, "amount_code")
    assert reviewed["changes"]["changed_types"] == 0
    result = action(client, dataset, reviewed).json()["dataset"]
    column = options(client, result)["columns"][0]
    assert (column["name"], column["logical_type"]) == ("amount_code", "decimal")


def test_execution_failure_retains_prior_preview(env, monkeypatch):
    from app.transformations.registry import OPERATIONS, RENAME

    client, _, _ = env
    dataset = install(client, "one.csv", b"a\n1\n")
    reviewed = preview(client, dataset)

    def fail(*_args):
        raise RuntimeError("fixture")

    monkeypatch.setitem(OPERATIONS, RENAME.info.id, replace(RENAME, execute=fail))
    error(
        request_preview(
            client, dataset, reviewed["parameters"]["column_id"], "another"
        ),
        500,
        "EXECUTION_FAILED",
    )
    assert current(client, dataset) == reviewed


def test_pending_writer_cannot_publish_after_session_expiry(env, monkeypatch):
    from app.transformations import service

    client, clock, store = env
    dataset = install(client, "one.csv", b"a\n1\n")
    prior = preview(client, dataset)
    owner = store.owners[token(client)]
    execute = service.execute
    started, release = threading.Event(), threading.Event()

    def pause(*args):
        started.set()
        assert release.wait(5)
        return execute(*args)

    monkeypatch.setattr(service, "execute", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        attempt = pool.submit(
            request_preview, client, dataset, prior["parameters"]["column_id"], "later"
        )
        try:
            assert started.wait(5)
            error(action(client, dataset, prior), 409, "TRANSFORM_BUSY")
            clock.advance(hours=3)
            store.sweep()
            assert owner.ended and owner.path.exists()
        finally:
            release.set()
        error(attempt.result(timeout=10), 401, "SESSION_EXPIRED")
    assert not owner.path.exists()
    assert store.files.total == 0


def test_import_and_transformation_share_pending_capacity(env):
    client, _, store = env
    dataset = install(client, "one.csv", b"a\n1\n")
    store.limits = replace(store.limits, pending=1)
    preview(client, dataset)
    response = client.post(
        f"{API}/datasets/import/preview",
        headers=MUTATION,
        files={"file": ("another.csv", b"other\n2\n")},
    )
    error(response, 429, "PREVIEW_LIMIT")
    replacement = preview(client, dataset, "replace_pending")
    assert current(client, dataset) == replacement
