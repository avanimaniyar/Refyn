import csv
import json
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from test_exploration import API, MUTATION, install
from test_history import commit, navigate, review
from test_storage_sessions import Clock, token
from test_transformations import error, options, target

from app.exports import serializers
from app.exports.replay import replay
from app.ingestion.parsers import MISSING_FIELD
from app.ingestion.samples import SAMPLES, sample_bytes
from app.ingestion.validation import ImportErrorResponse
from app.main import create_app
from app.storage.snapshots import Snapshot, SnapshotColumn, SnapshotRow
from app.transformations.catalog import OPERATIONS

ATTACK = "');__import__('pathlib').Path('injected').touch();# <script>alert(1)</script>"


def exports(dataset):
    return f"{API}/datasets/{dataset['id']}/exports"


@pytest.fixture
def workspace(tmp_path):
    clock = Clock()
    with TestClient(create_app(tmp_path / "storage", clock=clock)) as client:
        client.post(f"{API}/sessions", headers=MUTATION)
        yield client, clock


def applied(client, dataset, operation, parameters, approve=False):
    preview = review(client, dataset, operation, parameters)
    assert preview["has_changes"], preview
    return commit(client, dataset, preview, approve=approve)


def run_bundle(client, dataset, source, directory, wrong_source=False):
    version_id = target(dataset)["version_id"]
    response = client.get(
        f"{exports(dataset)}/replay", params={"version_id": version_id}
    )
    assert response.status_code == 200, response.text
    directory.mkdir()
    with ZipFile(BytesIO(response.content)) as archive:
        assert all(
            not name.startswith("/") and ".." not in Path(name).parts
            for name in archive.namelist()
        )
        archive.extractall(directory)
    input_file = directory / "source.data"
    input_file.write_bytes(source)
    output = directory / "output.jsonl"
    result = subprocess.run(
        [sys.executable, str(directory / "replay.py"), str(input_file), str(output)],
        cwd=directory,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    store = client.app.state.import_store
    owner = store.owners[token(client)]
    expected = owner.active.path / "versions" / version_id / "snapshot.jsonl"
    assert output.read_bytes() == expected.read_bytes()
    assert not (directory / "injected").exists()
    if wrong_source:
        input_file.write_bytes(source[:-1] + b" ")
        result = subprocess.run(
            [
                sys.executable,
                str(directory / "replay.py"),
                str(input_file),
                str(directory / "bad.jsonl"),
            ],
            cwd=directory,
            capture_output=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        assert result.returncode != 0 and "differs from the original" in result.stderr
        assert not (directory / "bad.jsonl").exists()


def test_serializers_fidelity_and_safety(monkeypatch):
    base = Snapshot(
        tuple(
            SnapshotColumn(str(i), name)
            for i, name in enumerate(
                (
                    "=header",
                    "id",
                    "integer",
                    "decimal",
                    "date",
                    "null",
                    "absent",
                    "empty",
                    "bool",
                )
            )
        ),
        (
            SnapshotRow(
                "one",
                (
                    " \u200b\t=1+1",
                    "001",
                    -999999999999999999,
                    Decimal("1.234567890123456789"),
                    datetime(2026, 1, 2, 3, 4, tzinfo=UTC),
                    None,
                    MISSING_FIELD,
                    "",
                    True,
                ),
            ),
        ),
    )
    csv_bytes = serializers.csv_artifact(base, ";", True, True)
    assert csv_bytes.startswith(b"\xef\xbb\xbf")
    header, row = csv.reader(StringIO(csv_bytes.decode("utf-8-sig")), delimiter=";")
    assert header[0] == "'=header" and row[0] == "' \u200b\t=1+1"
    assert row[1:4] == ["001", "-999999999999999999", "1.234567890123456789"]
    assert row[5:8] == ["", "", ""]
    assert serializers.spreadsheet_text("\u00a0\ufeff@SUM(1)") == "'\u00a0\ufeff@SUM(1)"

    xlsx = load_workbook(BytesIO(serializers.xlsx_artifact(base, "sample", "V01")))
    try:
        sheet = xlsx.active
        assert sheet["A1"].data_type == sheet["A2"].data_type == "s"
        assert sheet["B2"].value == "001" and sheet["B2"].data_type == "s"
        assert sheet["C2"].value == "-999999999999999999"
        assert sheet["D2"].value == "1.234567890123456789"
        assert sheet["E2"].value == "2026-01-02T03:04:00+00:00"
        assert sheet["I2"].value is True
        assert sheet.freeze_panes == "A2"
    finally:
        xlsx.close()
    document = b"".join(serializers.json_records(base, True))
    value = json.loads(document, parse_float=Decimal)[0]
    assert value["null"] is None and "absent" not in value and value["empty"] == ""
    assert value["decimal"] == Decimal("1.234567890123456789")
    assert value["integer"] == -999999999999999999
    assert json.loads(serializers.json_value(float("nan"))) == "nan"
    monkeypatch.setenv("REFYN_MAX_EXPORT_BYTES", "10")
    with pytest.raises(ImportErrorResponse, match="size limit"):
        serializers.csv_artifact(base, ",", True, False)
    with pytest.raises(ImportErrorResponse, match="size limit"):
        serializers.xlsx_artifact(base, "test", "V01")


def test_version_bound_downloads_report_and_expiry(workspace):
    client, clock = workspace
    original = install(
        client,
        "qé.json",
        b'[{"<script>alert(1)</script>":"raw-sensitive-row","number":1},{"number":2}]',
    )
    key = options(client, original)["columns"][0]["id"]
    changed = applied(
        client, original, "rename_column", {"column_id": key, "new_name": ATTACK}
    )
    url = exports(changed)
    first_id = target(original)["version_id"]
    cap = client.get(url, params={"version_id": first_id}).json()
    assert cap["dataset"]["active_version"]["number"] == "V01"
    assert len(cap["versions"]) == 2
    response = client.get(
        f"{url}/data", params={"format": "json", "version_id": first_id}
    )
    assert response.json()[0]["<script>alert(1)</script>"] == "raw-sensitive-row"
    assert response.headers["cache-control"] == "no-store"
    assert (
        response.headers["content-disposition"]
        == 'attachment; filename="refyn-q-V01.json"'
    )
    html = client.get(f"{url}/quality-report")
    assert html.status_code == 200, html.text
    assert "<script>" not in html.text and "&lt;script&gt;" in html.text
    assert "raw-sensitive-row" not in html.text and "@media print" in html.text
    history = client.get(f"{url}/history").json()
    assert history["operations"][0]["parameters"]["new_name"] == ATTACK
    error(
        client.get(f"{url}/data", params={"format": "json", "bom": True}),
        422,
        "EXPORT_OPTIONS",
    )

    undone = navigate(client, changed, "undo").json()
    assert client.get(f"{url}/history").json()["operations"] == []
    assert (
        client.get(f"{url}/data", params={"format": "json"}).headers["x-refyn-version"]
        == "V01"
    )
    redone = navigate(client, undone, "redo").json()
    assert redone["active_version"] == changed["active_version"]
    undone = navigate(client, redone, "undo").json()
    branch = applied(
        client,
        undone,
        "rename_column",
        {"column_id": key, "new_name": "Branch"},
        approve=True,
    )
    assert branch["active_version"]["number"] == "V03"
    error(
        client.get(
            f"{url}/history", params={"version_id": target(changed)["version_id"]}
        ),
        404,
        "VERSION_NOT_FOUND",
    )
    assert (
        len(client.get(f"{API}/datasets/{original['id']}/history").json()["versions"])
        == 2
    )
    old_token = token(client)
    client.cookies.clear()
    client.post(f"{API}/sessions", headers=MUTATION)
    error(client.get(f"{url}/data", params={"format": "csv"}), 404, "DATASET_NOT_FOUND")
    client.cookies.set("refyn_import", old_token)
    clock.advance(hours=3)
    error(client.get(f"{url}/replay"), 401, "SESSION_EXPIRED")


def typed(kind, value):
    return {"kind": kind, "value": value}


CASES = {
    "derive_column": lambda ids, _: {
        "column_id": ids["amount"],
        "method": "standard",
        "name": "scaled",
        "allow_rounding": True,
    },
    "group_impute": lambda ids, _: {
        "column_id": ids["amount"],
        "method": "median",
        "groups": [ids["label"]],
        "minimum": 2,
        "fallback": "leave",
        "missing_keys": "leave",
        "indicator": "was_missing",
    },
    "set_missing_policy": lambda ids, _: {
        "column_id": ids["placeholder"],
        "policy": {"empty": True},
    },
    "rename_column": lambda ids, _: {"column_id": ids["label"], "new_name": ATTACK},
    "drop_columns": lambda ids, _: {"column_ids": [ids["label"]]},
    "select_columns": lambda ids, _: {"column_ids": [ids["amount"]]},
    "reorder_columns": lambda ids, _: {
        "column_ids": list(reversed(list(ids.values())))
    },
    "filter_rows": lambda ids, _: {
        "conditions": [
            {"column_id": ids["amount"], "operator": "greater_than", "value": "6"}
        ],
        "combine": "and",
        "action": "keep",
    },
    "sort_rows": lambda ids, _: {
        "keys": [{"column_id": ids["amount"], "direction": "desc", "missing": "last"}]
    },
    "fill_missing": lambda ids, _: {"column_id": ids["amount"], "method": "median"},
    "remove_missing_rows": lambda ids, _: {
        "column_ids": [ids["amount"]],
        "match": "any",
    },
    "convert_placeholders": lambda ids, _: {
        "column_id": ids["placeholder"],
        "match": "empty",
    },
    "remove_duplicates": lambda ids, _: {
        "scope": "selected",
        "column_ids": [ids["label"]],
        "keep": "last",
    },
    "treat_outliers": lambda ids, rows: {
        "column_id": ids["amount"],
        "method": "iqr",
        "treatment": "remove",
        "scope": "selected",
        "row_ids": [rows[-2].id],
    },
    "clean_text": lambda ids, _: {"column_id": ids["label"], "method": "trim"},
    "find_replace": lambda ids, _: {
        "column_id": ids["label"],
        "method": "exact",
        "source": typed("text", " North "),
        "replacement": typed("text", ATTACK),
    },
    "map_categories": lambda ids, rows: {
        "column_id": ids["label"],
        "mappings": [{"source_row_id": rows[0].id, "target": typed("text", ATTACK)}],
    },
    "convert_type": lambda ids, _: {"column_id": ids["amount"], "target": "text"},
    "parse_format_date": lambda ids, _: {
        "column_id": ids["day"],
        "method": "parse_date",
        "format": "dmy",
    },
}


def test_legacy_replay_without_optional_metadata(tmp_path, workspace):
    client, _ = workspace
    source = b"price\n1.234\n2.345\n"
    first = install(client, "legacy.csv", source)
    last = applied(
        client,
        first,
        "convert_type",
        {
            "column_name": "price",
            "target": "decimal",
            "numeric_locale": "plain",
        },
    )
    response = client.get(
        f"{exports(last)}/replay", params={"version_id": target(last)["version_id"]}
    )
    with ZipFile(BytesIO(response.content)) as archive:
        workflow = json.loads(archive.read("workflow.json"))
    for key in ("original_columns", "selected_columns"):
        for column in workflow[key]:
            for field in ("type_source", "missing_policy", "type_evidence"):
                column.pop(field)
    op = workflow["operations"][0]
    op["transformation"]["schema_version"] = 1
    for key in ("numeric_locale", "percent", "currency", "accounting"):
        op["parameters"].pop(key)
    path = tmp_path / "legacy.csv"
    path.write_bytes(source)
    snapshot, _ = replay(path, workflow)
    assert snapshot.rows[0].values == (Decimal("1.234"),)
    op["transformation"]["schema_version"] = 999
    with pytest.raises(ValueError, match="unsupported operation"):
        replay(path, workflow)
    op["transformation"]["schema_version"] = 1
    workflow["selected_columns"][0].pop("name")
    with pytest.raises(ValueError, match="different result"):
        replay(path, workflow)


@pytest.mark.parametrize("operation", list(CASES))
def test_replay_registry_operations(tmp_path, workspace, operation):
    assert set(CASES) == set(OPERATIONS)
    client, _ = workspace
    records = [
        {
            "amount": value,
            "label": " North " if i % 2 == 0 else "South",
            "placeholder": "",
            "day": "31/01/2025",
        }
        for i, value in enumerate([1, 2, 3, 4, 5, 6, 7, 8, 400, None])
    ]
    source = json.dumps(records).encode()
    initial = install(client, "controlled.json", source)
    ids = {
        column["name"]: column["id"] for column in options(client, initial)["columns"]
    }
    store = client.app.state.import_store
    snapshot = store.read_version(token(client), initial["id"])
    final = applied(client, initial, operation, CASES[operation](ids, snapshot.rows))
    run_bundle(
        client,
        final,
        source,
        tmp_path / "bundle",
        wrong_source=operation == "find_replace",
    )


@pytest.mark.parametrize("sample", list(SAMPLES))
def test_replay_samples_and_history(tmp_path, workspace, sample):
    client, _ = workspace
    source = sample_bytes(sample)
    initial = install(client, SAMPLES[sample].filename, source)
    columns = options(client, initial)["columns"]
    first = applied(
        client,
        initial,
        "rename_column",
        {"column_id": columns[0]["id"], "new_name": "Record"},
    )
    second = applied(
        client,
        first,
        "reorder_columns",
        {"column_ids": [column["id"] for column in reversed(columns)]},
    )
    back = navigate(client, second, "undo").json()
    branch = applied(
        client, back, "drop_columns", {"column_ids": [columns[-1]["id"]]}, approve=True
    )
    run_bundle(client, branch, source, tmp_path / "branch")
    restored = applied(client, branch, "restore_original", {})
    run_bundle(client, restored, source, tmp_path / "restored")


def test_zero_rows_preview_isolation_and_failed_generation(workspace, monkeypatch):
    client, _ = workspace
    initial = install(client, "zero.csv", b"amount,label\n1,hello\n")
    url = exports(initial)
    column = options(client, initial)["columns"][0]["id"]
    reviewed = review(
        client,
        initial,
        "filter_rows",
        {
            "conditions": [
                {"column_id": column, "operator": "greater_than", "value": "9"}
            ],
            "combine": "and",
            "action": "keep",
        },
    )
    response = client.get(f"{url}/data", params={"format": "json"})
    assert response.json() == [{"amount": "1", "label": "hello"}]
    dataset = commit(client, initial, reviewed)
    assert dataset["active_version"]["row_count"] == 0
    assert client.get(f"{url}/data", params={"format": "json"}).json() == []
    assert (
        client.get(f"{url}/data", params={"format": "csv"}).text == "amount,label\r\n"
    )
    xlsx = client.get(f"{url}/data", params={"format": "xlsx"})
    workbook = load_workbook(BytesIO(xlsx.content))
    try:
        assert list(workbook.active.values) == [("amount", "label")]
    finally:
        workbook.close()
    assert client.get(f"{url}/quality-report").status_code == 200
    store = client.app.state.import_store
    before = dict(store.files.files)

    def broken(*args):
        raise OSError("injected XLSX export failure")

    monkeypatch.setattr(serializers.MemoryWorkbookWriter, "write_data", broken)
    error(
        client.get(f"{url}/data", params={"format": "xlsx"}), 500, "STORAGE_UNAVAILABLE"
    )
    assert store.files.files == before
    assert (
        client.get(f"{API}/datasets/{initial['id']}/history").json()["dataset"][
            "active_version"
        ]
        == dataset["active_version"]
    )


def test_xlsx_source_is_replayed_with_selected_sheet(tmp_path, workspace):
    client, _ = workspace
    from openpyxl import Workbook

    book = Workbook()
    book.active.title = "Skip"
    sheet = book.create_sheet("Original")
    sheet.append(["key", "when", "valid"])
    sheet.append(["001", datetime(2025, 1, 2, 3, 4), True])
    sheet.append(["002", datetime(2025, 1, 3, 2, 1), False])
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    source = buffer.getvalue()
    staged = client.post(
        f"{API}/datasets/import/preview",
        headers=MUTATION,
        files={"file": ("book.xlsx", source)},
        data={"options": '{"sheet":"Original"}'},
    )
    assert staged.status_code == 200, staged.text
    data = staged.json()
    response = client.post(
        f"{API}/datasets/import/confirm",
        headers=MUTATION,
        json={
            "staged_import_id": data["staged_import_id"],
            "revision": data["revision"],
            "replace": False,
        },
    )
    assert response.status_code == 200, response.text
    run_bundle(client, response.json(), source, tmp_path / "xlsx-bundle")


def test_export_escapes_malicious_filename_and_replays_it_as_data(tmp_path, workspace):
    client, _ = workspace
    source = b'[{"name":"example"}]'
    dataset = install(client, "<svg onload=alert(1)>é.json", source)
    url = exports(dataset)
    html = client.get(f"{url}/quality-report")
    assert html.status_code == 200, html.text
    assert "<svg" not in html.text and "&lt;svg" in html.text
    assert (
        html.headers["content-disposition"]
        == 'attachment; filename="refyn-svg-onload-alert-1-V01-quality.html"'
    )
    run_bundle(client, dataset, source, tmp_path / "unsafe-name")
