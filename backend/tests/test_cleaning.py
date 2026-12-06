from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from test_exploration import API, MUTATION, install, query

from app.exploration.schemas import ExplorerColumn
from app.ingestion.parsers import MISSING_FIELD
from app.ingestion.validation import ImportErrorResponse, Limits
from app.main import create_app
from app.storage.snapshots import Snapshot, SnapshotColumn, SnapshotRow
from app.transformations.engine import execute
from app.transformations.schemas import PreviewRequest

COLUMNS = ["a" * 32, "b" * 32]


def fixture(values, names=("measure",), kinds=("decimal",)):
    columns = [
        ExplorerColumn(
            id=COLUMNS[i], name=name, storage_dtype="object", logical_type=kind
        )
        for i, (name, kind) in enumerate(zip(names, kinds, strict=True))
    ]
    snapshot = Snapshot(
        tuple(SnapshotColumn(column.id, column.name) for column in columns),
        tuple(
            SnapshotRow(f"{index:032x}", item if isinstance(item, tuple) else (item,))
            for index, item in enumerate(values, 1)
        ),
    )
    return snapshot, columns


def run(data, operation, **params):
    snapshot, columns = data
    if operation not in {"remove_missing_rows", "remove_duplicates"}:
        params.setdefault("column_id", COLUMNS[0])
    request = PreviewRequest(
        dataset_id="c" * 32, version_id="d" * 32, operation=operation, parameters=params
    )
    return execute(request, snapshot, columns, Limits())


def values(result):
    return [row.values[0] for row in result.execution.snapshot.rows]


def typed(kind, value=""):
    return {"kind": kind, "value": value}


@pytest.mark.parametrize(
    ("method", "expected"), [("mean", Decimal("2.5")), ("median", Decimal("2.5"))]
)
def test_numeric_imputation(method, expected):
    result = run(
        fixture([2, None, 3, MISSING_FIELD], kinds=("integer",)),
        "fill_missing",
        method=method,
    )
    assert values(result) == [2, expected, 3, expected]
    assert result.changes.changed_types == 1
    assert result.execution.summary["Values filled"] == 2
    assert result.changes.modified_cells == 2


def test_inexact_imputation_and_ties():
    data = fixture([1, 1, 2, None])
    with pytest.raises(ImportErrorResponse, match="rounding"):
        run(data, "fill_missing", method="mean")
    assert run(
        data, "fill_missing", method="mean", allow_rounding=True
    ).execution.warnings
    assert values(run(data, "fill_missing", method="mode"))[-1] == 1
    tied = fixture([True, 1, None], kinds=("mixed",))
    with pytest.raises(ImportErrorResponse, match="tie"):
        run(tied, "fill_missing", method="mode")
    result = run(tied, "fill_missing", method="mode", mode_row_id=f"{1:032x}")
    assert values(result)[-1] is True
    with pytest.raises(ImportErrorResponse, match="no compatible"):
        run(fixture([None, MISSING_FIELD]), "fill_missing", method="median")
    with pytest.raises(ImportErrorResponse, match="identifier"):
        run(fixture([1, None], names=("customerId",)), "fill_missing", method="median")
    with pytest.raises(ImportErrorResponse, match="incompatible"):
        run(data, "fill_missing", method="custom", replacement=typed("text", "4"))
    assert (
        values(
            run(data, "fill_missing", method="custom", replacement=typed("number", "4"))
        )[-1]
        == 4
    )


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("forward", [None, "a", "a", "c", "c"]),
        ("backward", ["a", "a", "c", "c", None]),
    ],
)
def test_directional_fill(method, expected):
    result = run(
        fixture([None, "a", MISSING_FIELD, "c", None], kinds=("text",)),
        "fill_missing",
        method=method,
    )
    assert values(result) == expected
    assert result.execution.summary["Missing remaining"] == 1


def test_missing_scope_and_placeholders():
    data = fixture(
        [(None, 1), (MISSING_FIELD, None), ("", "NA"), (2, MISSING_FIELD)],
        names=("one", "two"),
        kinds=("mixed", "mixed"),
    )
    assert (
        len(values(run(data, "remove_missing_rows", column_ids=COLUMNS, match="all")))
        == 3
    )
    assert values(
        run(data, "remove_missing_rows", column_ids=COLUMNS, match="any")
    ) == [""]
    text = fixture(["", " ", "NA", "na", None, MISSING_FIELD], kinds=("text",))
    assert values(run(text, "convert_placeholders", match="empty")) == [
        None,
        " ",
        "NA",
        "na",
        None,
        MISSING_FIELD,
    ]
    assert values(run(text, "convert_placeholders", match="whitespace")) == [
        "",
        None,
        "NA",
        "na",
        None,
        MISSING_FIELD,
    ]
    assert values(
        run(
            text,
            "convert_placeholders",
            match="literal",
            value="NA",
            case_sensitive=False,
        )
    ) == ["", " ", None, None, None, MISSING_FIELD]


def test_duplicates_preserve_identity_and_show_subset_differences():
    data = fixture(
        [
            (1, "first"),
            (True, "boolean"),
            (1, "last"),
            (None, ""),
            (MISSING_FIELD, ""),
            (None, ""),
        ],
        names=("key", "note"),
        kinds=("mixed", "text"),
    )
    first = run(data, "remove_duplicates", scope="full", keep="first")
    assert first.execution.summary["Duplicate groups"] == 1
    assert first.changes.removed_rows == 1 and first.changes.modified_cells == 0
    last = run(
        data,
        "remove_duplicates",
        scope="selected",
        column_ids=[COLUMNS[0]],
        keep="last",
    )
    assert [int(row.id, 16) for row in last.execution.snapshot.rows] == [2, 3, 5, 6]
    assert last.execution.summary["Duplicate groups"] == 2
    assert last.examples[0].before.text == "first"
    assert last.examples[0].after.text == "last"


@pytest.mark.parametrize("method", ["iqr", "zscore"])
def test_outlier_treatments_validate_flags(method):
    data = fixture([*range(1, 21), 1000], kinds=("integer",))
    row = f"{21:032x}"
    with pytest.raises(ImportErrorResponse, match="flagged"):
        run(
            data,
            "treat_outliers",
            method=method,
            treatment="remove",
            scope="selected",
            row_ids=[f"{1:032x}"],
        )
    removed = run(
        data,
        "treat_outliers",
        method=method,
        treatment="remove",
        scope="selected",
        row_ids=[row],
    )
    assert values(removed) == list(range(1, 21))
    assert len(removed.examples) == 1
    evidence = removed.examples[0]
    assert (evidence.row_id, evidence.position, evidence.column_id) == (
        row,
        21,
        COLUMNS[0],
    )
    assert evidence.before.text == "1000"
    assert evidence.after is None
    capped = run(data, "treat_outliers", method=method, treatment="cap", scope="all")
    assert float(values(capped)[-1]) == capped.execution.summary["Upper bound"]
    replaced = run(
        data,
        "treat_outliers",
        method=method,
        treatment="replace",
        scope="selected",
        row_ids=[row],
        replacement=typed("number", "8.5"),
    )
    assert values(replaced)[-1] == Decimal("8.5")
    assert values(replaced)[:-1] == list(range(1, 21))


@pytest.mark.parametrize(
    ("method", "expected"),
    [
        ("trim", "straße  HÉLLO"),
        ("normalize_whitespace", " straße HÉLLO "),
        ("lower", " straße  héllo "),
        ("upper", " STRASSE  HÉLLO "),
        ("title", " Straße  Héllo "),
    ],
)
def test_unicode_text_cleaning(method, expected):
    result = run(
        fixture([" straße  HÉLLO ", True, None, MISSING_FIELD], kinds=("mixed",)),
        "clean_text",
        method=method,
    )
    assert values(result) == [expected, True, None, MISSING_FIELD]
    assert result.execution.summary["Non-text present cells skipped"] == 1


def test_literal_find_and_category_mapping():
    text = fixture(["A.a.A", "a", "b", "z", None, MISSING_FIELD], kinds=("text",))
    replaced = run(
        text,
        "find_replace",
        method="substring",
        source=typed("text", "a."),
        replacement=typed("text", "$1"),
        case_sensitive=False,
    )
    assert values(replaced)[0] == "$1$1A"
    assert replaced.execution.summary["Occurrences matched"] == 2
    exact = run(
        fixture([1, "1", True, Decimal("1.0"), MISSING_FIELD], kinds=("mixed",)),
        "find_replace",
        method="exact",
        source=typed("number", "1"),
        replacement=typed("number", "2"),
    )
    assert values(exact) == [2, "1", True, Decimal("1.0"), MISSING_FIELD]
    mapping = [
        {"source_row_id": f"{index:032x}", "target": typed("text", target)}
        for index, target in ((2, "b"), (3, "z"))
    ]
    result = run(text, "map_categories", mappings=mapping)
    assert values(result)[1:4] == ["b", "z", "z"]
    assert result.execution.warnings
    with pytest.raises(ImportErrorResponse, match="once"):
        run(text, "map_categories", mappings=[mapping[0]] * 2)


def test_type_conversion_precision_policies_and_boolean():
    data = fixture(
        ["001", "2", "1.234567890123456789", "1e-800", "NA", None, MISSING_FIELD],
        kinds=("text",),
    )
    blocked = run(data, "convert_type", target="integer")
    assert (
        not blocked.has_changes and blocked.execution.summary["Failed conversions"] == 4
    )
    assert blocked.examples[0].kind == "conversion_failure"
    result = run(data, "convert_type", target="decimal", failures="preserve")
    assert values(result) == [
        "001",
        Decimal(2),
        Decimal("1.234567890123456789"),
        Decimal("1e-800"),
        "NA",
        None,
        MISSING_FIELD,
    ]
    assert result.execution.columns[0].logical_type == "mixed"
    result = run(
        data,
        "convert_type",
        target="integer",
        failures="null",
        allow_identifier_loss=True,
    )
    assert values(result) == [1, 2, None, None, None, None, MISSING_FIELD]
    result = run(
        fixture(["yes", "false", "nonempty"], kinds=("text",)),
        "convert_type",
        target="boolean",
        failures="preserve",
        boolean_tokens="extended",
    )
    assert values(result) == [True, False, "nonempty"]
    assert values(
        run(fixture([10**80], kinds=("integer",)), "convert_type", target="text")
    ) == [str(10**80)]


def test_dates_ambiguity_and_timezone():
    ambiguous = fixture(["03/04/2024", "31/01/2024"], kinds=("text",))
    rejected = run(ambiguous, "convert_type", target="date")
    assert not rejected.has_changes
    assert "specify a different source format" in rejected.examples[0].reason
    assert values(
        run(ambiguous, "parse_format_date", method="parse_date", format="dmy")
    ) == [date(2024, 4, 3), date(2024, 1, 31)]
    result = run(
        ambiguous,
        "parse_format_date",
        method="parse_date",
        format="mdy",
        failures="null",
    )
    assert values(result) == [date(2024, 3, 4), None]
    parsed = run(
        fixture(["2024-04-03T11:24:00+05:30", "2024-04-03T11:24:00"], kinds=("text",)),
        "parse_format_date",
        method="parse_datetime",
        format="iso",
    )
    aware, naive = values(parsed)
    assert aware.utcoffset() == timedelta(hours=5, minutes=30)
    assert naive.tzinfo is None
    data = fixture([aware, naive], kinds=("datetime",))
    assert not run(
        data, "parse_format_date", method="format_text", format="dmy"
    ).has_changes
    assert values(run(data, "parse_format_date", method="format_text", format="iso"))[
        0
    ].endswith("+05:30")
    assert (
        values(
            run(
                data,
                "parse_format_date",
                method="format_text",
                format="dmy",
                allow_time_loss=True,
            )
        )
        == ["03/04/2024"] * 2
    )
    assert isinstance(aware, datetime)


def test_clean_apply_and_inspection_owner_binding(tmp_path):
    with TestClient(create_app(tmp_path / "work")) as client:
        client.post(f"{API}/sessions", headers=MUTATION)
        original = b'[{"spend":2},{"spend":4},{"spend":null},{"other":"NA"}]'
        dataset = install(client, "small.json", original)
        path = f"{API}/transformations"
        scope = {
            "dataset_id": dataset["id"],
            "version_id": dataset["active_version"]["id"],
        }
        catalog = client.get(f"{path}/operations", params=scope).json()
        column = catalog["columns"][0]["id"]
        lookup = {**scope, "column_id": column, "kind": "mode"}
        modes = client.get(f"{path}/values", params=lookup)
        assert modes.status_code == 200 and modes.json()["total"] == 2
        foreign = TestClient(client.app)
        foreign.post(f"{API}/sessions", headers=MUTATION)
        assert foreign.get(f"{path}/values", params=lookup).status_code == 404
        before = query(client, dataset).json()
        preview = client.post(
            f"{path}/preview",
            headers=MUTATION,
            json={
                **scope,
                "operation": "fill_missing",
                "parameters": {"column_id": column, "method": "median"},
            },
        ).json()
        assert preview["summary"]["Values filled"] == 2
        assert query(client, dataset).json() == before
        assert (
            client.post(
                f"{path}/discard",
                headers=MUTATION,
                json={**scope, "preview_id": preview["preview_id"]},
            ).status_code
            == 204
        )
        preview = client.post(
            f"{path}/preview",
            headers=MUTATION,
            json={
                **scope,
                "operation": "fill_missing",
                "parameters": {"column_id": column, "method": "median"},
            },
        ).json()
        applied = client.post(
            f"{path}/apply",
            headers=MUTATION,
            json={**scope, "preview_id": preview["preview_id"]},
        )
        assert applied.status_code == 200, applied.text
        dataset_new = applied.json()["dataset"]
        assert dataset_new["active_version"]["number"] == "V02"
        assert query(client, dataset).status_code == 409
        after = query(client, dataset_new).json()
        assert [row["id"] for row in before["rows"]] == [
            row["id"] for row in after["rows"]
        ]
        assert all(row["cells"][0]["kind"] == "integer" for row in after["rows"])
        quality = client.get(
            f"{API}/datasets/{dataset['id']}/quality",
            params={"version_id": dataset_new["active_version"]["id"]},
        ).json()
        assert quality["missing_cells"] == 3


def test_calculated_fill_rejects_underflow_without_losing_exact_digits():
    data = fixture([Decimal("5e-324"), 0, 0, 0, None])
    with pytest.raises(ImportErrorResponse, match="underflow"):
        run(data, "fill_missing", method="mean")
    exact = Decimal("1.123456789012345678901234567890123456789")
    result = run(
        fixture([exact, None]), "fill_missing", method="mean", allow_rounding=True
    )
    assert values(result)[-1] == exact
    assert not result.execution.warnings
