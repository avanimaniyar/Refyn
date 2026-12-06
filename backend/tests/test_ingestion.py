import io
import json
from datetime import UTC, datetime, timedelta
from zipfile import ZipFile

import numpy as np
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.ingestion.inference import preview_cell
from app.ingestion.parsers import MISSING_FIELD
from app.main import create_app

API = "/api/v1"
MUTATION = {"X-Refyn-Import": "1"}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "imports")) as browser:
        assert browser.post(f"{API}/sessions", headers=MUTATION).status_code == 200
        yield browser


def upload(client, filename, content, options=None):
    fields = {} if options is None else {"options": json.dumps(options)}
    return client.post(
        f"{API}/datasets/import/preview",
        headers=MUTATION,
        files={"file": (filename, content, "application/octet-stream")},
        data=fields,
    )


def configure(client, preview, **options):
    return client.patch(
        f"{API}/datasets/import/preview/{preview['staged_import_id']}",
        headers=MUTATION,
        json=options,
    )


def confirm(client, preview, replace=False):
    return client.post(
        f"{API}/datasets/import/confirm",
        headers=MUTATION,
        json={
            "staged_import_id": preview["staged_import_id"],
            "revision": preview["revision"],
            "replace": replace,
        },
    )


def workbook_bytes():
    book = Workbook()
    book.active.title = "Empty"
    data = book.create_sheet("Data")
    data.append(["Report"])
    data.append(["Item", "Recorded", "Calculated", "Qty"])
    data.append(["001", datetime(2025, 1, 3, 12), "=SUM(4,8)", 3])
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
def test_detects_csv_dialect_and_preserves_strings(client, delimiter):
    content = f"id{delimiter}amount{delimiter}date{delimiter}mark\n001{delimiter}1.25{delimiter}03/04/2025{delimiter}NA\n"
    response = upload(client, "numbers.csv", content.encode())
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["options"]["delimiter"] == delimiter
    assert result["rows"] == [["001", "1.25", "03/04/2025", "NA"]]
    assert [c["logical_type"] for c in result["dataset"]["columns"]] == [
        "text",
        "decimal",
        "text",
        "text",
    ]
    assert any("Ambiguous" in warning for warning in result["dataset"]["warnings"])


def test_manual_encoding_and_header_configuration(client):
    source = "report\nlabel;quantity\nCafé;1\n".encode("cp1252")
    assert (
        upload(client, "accent.csv", source).json()["error"]["code"]
        == "INVALID_ENCODING"
    )
    response = upload(
        client,
        "accent.csv",
        source,
        {"delimiter": ";", "encoding": "cp1252", "header_row": 2},
    )
    assert response.status_code == 200, response.text
    assert response.json()["rows"] == [["Café", "1"]]
    no_header = configure(
        client, response.json(), delimiter=";", encoding="cp1252", header_row=1
    )
    assert no_header.json()["error"]["code"] == "ROW_WIDTH"
    utf16 = upload(
        client,
        "bom.csv",
        "North|14\nSouth|20\n".encode("utf-16"),
        {"delimiter": "|", "header_row": None},
    )
    assert utf16.json()["options"]["encoding"] == "utf-16"
    assert utf16.json()["dataset"]["columns"][0]["name"] == "Column 1"
    assert utf16.json()["rows"][0] == ["North", "14"]


def test_csv_multiline_quotes_and_ambiguity(client):
    response = upload(
        client, "quoted.csv", b'label,comment\nSouth,"two\nlines, with ""quotes"""\n'
    )
    assert response.json()["rows"] == [["South", 'two\nlines, with "quotes"']]
    result = upload(client, "ambiguous.csv", b"a,b;c\n1,2;3\n").json()
    assert any("Multiple delimiters" in item for item in result["dataset"]["warnings"])


def test_xlsx_inventory_empty_sheet_and_parsed_sheet(client):
    data = workbook_bytes()
    unconfigured = upload(client, "workbook.xlsx", data).json()
    assert unconfigured["sheets"] == ["Empty", "Data"]
    assert unconfigured["dataset"] is None
    assert confirm(client, unconfigured).status_code == 409
    assert (
        configure(client, unconfigured, sheet="Empty").json()["error"]["code"]
        == "EMPTY_DATASET"
    )
    response = configure(client, unconfigured, sheet="Data", header_row=2)
    assert response.status_code == 200, response.text
    parsed = response.json()
    assert parsed["rows"] == [["001", "2025-01-03T12:00:00", None, 3]]
    assert parsed["dataset"]["columns"][1]["logical_type"] == "datetime"
    assert parsed["dataset"]["columns"][2]["logical_type"] == "uncertain"


def test_xlsx_macro_container_rejected(client):
    source = workbook_bytes()
    result = io.BytesIO()
    with ZipFile(io.BytesIO(source)) as workbook, ZipFile(result, "w") as container:
        for name in workbook.namelist():
            container.writestr(name, workbook.read(name))
        container.writestr("xl/vbaProject.bin", b"test fixture")
    assert upload(client, "macro.xlsx", result.getvalue()).status_code == 415


def test_json_missing_null_value_precision_and_logical_types(client):
    result = upload(
        client,
        "rows.json",
        b"""[
      {"enabled":true,"quantity":4,"date":"2025-02-03","exact":1.234567890123456789,"large":9007199254740993,"mixed":5,"missing":null},
      {"enabled":false,"quantity":0,"date":"2025-04-01","exact":0.5,"large":9,"mixed":"unknown"}
    ]""",
    )
    assert result.status_code == 200, result.text
    parsed = result.json()
    assert parsed["rows"][0] == [
        True,
        4,
        "2025-02-03",
        "1.234567890123456789",
        "9007199254740993",
        5,
        None,
    ]
    assert parsed["rows"][1][-1] is None
    assert [c["logical_type"] for c in parsed["dataset"]["columns"]] == [
        "boolean",
        "integer",
        "date",
        "decimal",
        "integer",
        "mixed",
        "uncertain",
    ]
    assert confirm(client, parsed).status_code == 200
    active = next(iter(client.app.state.import_store.owners.values())).active
    assert active is not None
    token = client.cookies.get("refyn_import")
    saved = client.app.state.import_store.read_version(token, active.id)
    assert saved.rows[0].values[-1] is None
    assert saved.rows[1].values[-1] is MISSING_FIELD


@pytest.mark.parametrize(
    ("filename", "data", "status", "code"),
    [
        ("empty.csv", b"", 422, "EMPTY_FILE"),
        ("only_header.csv", b"a,b\n", 422, "EMPTY_DATASET"),
        ("broken.csv", b'a,b\n1,"unterminated\n', 422, "MALFORMED_CSV"),
        ("bare_quote.csv", b'a,b\n1,say"no\n', 422, "MALFORMED_CSV"),
        ("ragged.csv", b"a,b\n1\n", 422, "ROW_WIDTH"),
        ("duplicate.csv", b"a,A\n1,2\n", 422, "DUPLICATE_COLUMN_NAME"),
        ("blank.csv", b"a,\n1,2\n", 422, "INVALID_COLUMN_NAME"),
        ("binary.csv", b"PK\x03\x04workbook", 415, "FORMAT_MISMATCH"),
        ("broken.xlsx", b"not a workbook", 422, "INVALID_WORKBOOK"),
        ("legacy.xls", b"legacy", 415, "UNSUPPORTED_FORMAT"),
        ("broken.json", b"[{", 422, "MALFORMED_JSON"),
        ("nonfinite.json", b'[{"x":Infinity}]', 422, "MALFORMED_JSON"),
        ("nested.json", b'[{"x":[1,2]}]', 422, "JSON_STRUCTURE"),
        ("inconsistent.json", b'[{"x":1},[2]]', 422, "JSON_STRUCTURE"),
        ("duplicate.json", b'[{"x":1,"x":2}]', 422, "DUPLICATE_COLUMN_NAME"),
        ("empty.json", b"[{}]", 422, "EMPTY_DATASET"),
    ],
)
def test_invalid_inputs(client, filename, data, status, code):
    response = upload(client, filename, data)
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code
    assert "traceback" not in response.text.lower()


@pytest.mark.parametrize(
    ("name", "value", "filename", "data", "code"),
    [
        ("MAX_UPLOAD_BYTES", "8", "cap.csv", b"a,b\n123456,67890\n", "UPLOAD_LIMIT"),
        ("MAX_ROWS", "1", "cap.csv", b"a\n1\n2\n", "DATASET_LIMIT"),
        ("MAX_COLUMNS", "1", "cap.csv", b"a,b\n1,2\n", "DATASET_LIMIT"),
        ("MAX_CELLS", "3", "cap.json", b'[{"a":1},{"b":2}]', "DATASET_LIMIT"),
        ("MAX_XLSX_BYTES", "100", "cap.xlsx", None, "WORKBOOK_LIMIT"),
        ("MAX_SNAPSHOT_BYTES", "8", "cap.csv", b"a\nabcdef\n", "SNAPSHOT_LIMIT"),
    ],
)
def test_resource_limits(monkeypatch, tmp_path, name, value, filename, data, code):
    monkeypatch.setenv(f"REFYN_{name}", value)
    with TestClient(create_app(tmp_path / "imports")) as browser:
        browser.post(f"{API}/sessions", headers=MUTATION)
        response = upload(
            browser, filename, data if data is not None else workbook_bytes()
        )
        assert response.status_code == 413, response.text
        assert response.json()["error"]["code"] == code


def test_preview_is_bounded_and_serializes_numpy_values(client):
    raw = "category,number\n" + "\n".join(
        f"{'A' if i % 2 else 'B'},{i}" for i in range(30)
    )
    preview = upload(client, "category.csv", raw.encode()).json()
    assert len(preview["rows"]) == 10
    assert preview["dataset"]["row_count"] == 30
    assert preview["dataset"]["columns"][0]["logical_type"] == "categorical"
    assert preview_cell(np.int64(3)) == 3
    assert preview_cell(np.float64(float("inf"))) is None
    assert preview_cell(np.bool_(True)) is True


def test_preview_ownership_revision_idempotency_and_replacement(client):
    raw = b"a,b\n1,2\n"
    preview = upload(client, "original.csv", raw).json()
    outsider = TestClient(client.app)
    outsider.post(f"{API}/sessions", headers=MUTATION)
    assert configure(outsider, preview, header_row=None).status_code == 404
    assert confirm(outsider, preview).status_code == 404
    assert (
        outsider.delete(
            f"{API}/datasets/import/preview/{preview['staged_import_id']}",
            headers=MUTATION,
        ).status_code
        == 404
    )
    revised = configure(client, preview, header_row=None).json()
    assert confirm(client, preview).status_code == 409
    accepted = confirm(client, revised).json()
    assert confirm(client, revised).json() == accepted
    assert accepted["row_count"] == 2
    owner = client.app.state.import_store.owners[client.cookies.get("refyn_import")]
    assert (owner.active.path / "source").read_bytes() == raw
    original = owner.active.path
    assert outsider.get(f"{API}/sessions/current").json()["dataset"] is None
    replacement = upload(client, "replacement.csv", b"a\n3\n").json()
    assert replacement["replacing"] is True
    assert (
        confirm(client, replacement).json()["error"]["code"] == "REPLACEMENT_REQUIRED"
    )
    assert (
        client.delete(
            f"{API}/datasets/import/preview/{replacement['staged_import_id']}",
            headers=MUTATION,
        ).status_code
        == 204
    )
    assert original.exists()
    recovered = client.get(f"{API}/sessions/current").json()["dataset"]
    assert recovered.pop("expires_at") >= accepted.pop("expires_at")
    assert recovered == accepted
    new_preview = upload(client, "replacement.csv", b"a\n3\n").json()
    assert (
        confirm(client, new_preview, replace=True).json()["filename"]
        == "replacement.csv"
    )
    assert not original.exists()


def test_expiration_and_mutation_protection(client):
    preview = upload(client, "expires.csv", b"a\n1\n").json()
    assert client.post(f"{API}/datasets/import/confirm", json={}).status_code == 403
    store = client.app.state.import_store
    owner = store.owners[client.cookies.get("refyn_import")]
    path = owner.stage.path
    owner.stage.preview.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    assert confirm(client, preview).status_code == 404
    assert not path.exists()
    fresh = upload(client, "expires.csv", b"a\n1\n").json()
    assert confirm(client, fresh).status_code == 200
    path = owner.active.path
    owner.last_activity = datetime.now(UTC) - timedelta(hours=3)
    assert client.get(f"{API}/sessions/current").json()["dataset"] is None
    assert not path.exists()


@pytest.mark.parametrize(
    "sample_id", ["retail-sales", "customer-records", "housing-prices"]
)
def test_sample_preview_and_download_use_same_bytes(client, sample_id):
    descriptors = client.get(f"{API}/datasets/samples").json()
    sample = next(sample for sample in descriptors if sample["id"] == sample_id)
    assert sample["synthetic"]
    expected_format = "json" if sample_id == "customer-records" else "csv"
    assert sample["format"] == expected_format
    assert sample["filename"] == f"{sample_id}.{expected_format}"
    download = client.get(f"{API}/datasets/samples/{sample_id}/download")
    assert (
        download.headers["content-disposition"]
        == f'attachment; filename="{sample["filename"]}"'
    )
    assert download.headers["content-type"].startswith(
        {"json": "application/json", "csv": "text/csv"}[expected_format]
    )
    assert (
        download.content
        == client.get(f"{API}/datasets/samples/{sample_id}/download").content
    )
    response = client.post(f"{API}/datasets/samples/{sample_id}", headers=MUTATION)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["dataset"]["row_count"] >= 180
    assert result["dataset"]["size_bytes"] == len(download.content)
    assert result["format"] == expected_format
    assert (
        result["rows"]
        == upload(client, sample["filename"], download.content).json()["rows"]
    )


def test_multipart_enforces_file_limit_without_content_length(monkeypatch, tmp_path):
    monkeypatch.setenv("REFYN_MAX_UPLOAD_BYTES", "8")
    with TestClient(create_app(tmp_path / "imports")) as browser:
        browser.post(f"{API}/sessions", headers=MUTATION)

        def chunks():
            yield b'--test\r\nContent-Disposition: form-data; name="file"; filename="a.csv"\r\n\r\n'
            yield b"a,b\n"
            yield b"1234567890"
            yield b"\r\n--test--\r\n"

        response = browser.post(
            f"{API}/datasets/import/preview",
            headers={**MUTATION, "Content-Type": "multipart/form-data; boundary=test"},
            content=chunks(),
        )
        assert "content-length" not in response.request.headers
        assert response.status_code == 413
        assert response.json()["error"]["details"]["max_bytes"] == 8


def test_xlsx_selected_coordinates_obey_shape_limits(monkeypatch, tmp_path):
    monkeypatch.setenv("REFYN_MAX_ROWS", "2")
    with TestClient(create_app(tmp_path / "imports")) as browser:
        browser.post(f"{API}/sessions", headers=MUTATION)
        metadata = upload(browser, "sheet.xlsx", workbook_bytes()).json()
        response = configure(browser, metadata, sheet="Data", header_row=2)
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "DATASET_LIMIT"


def test_native_and_string_number_representations_are_mixed(client):
    response = upload(client, "mixed.json", b'[{"x":5},{"x":"5"}]')
    assert response.status_code == 200
    assert response.json()["dataset"]["columns"][0]["logical_type"] == "mixed"
    assert response.json()["rows"] == [[5], ["5"]]
