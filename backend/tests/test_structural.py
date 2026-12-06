from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from test_exploration import API, MUTATION, install, query, version
from test_storage_sessions import token

from app.exploration.schemas import ExplorerColumn
from app.exploration.values import exact_row
from app.ingestion.parsers import MISSING_FIELD
from app.ingestion.validation import ImportErrorResponse, Limits
from app.main import create_app
from app.storage.snapshots import Snapshot, SnapshotColumn, SnapshotRow
from app.transformations.engine import execute
from app.transformations.schemas import PreviewRequest

IDS = ["a" * 32, "b" * 32, "c" * 32]


def fixture(rows, kinds):
    columns = [
        ExplorerColumn(
            id=IDS[i], name=f"field_{i}", storage_dtype="object", logical_type=kind
        )
        for i, kind in enumerate(kinds)
    ]
    base = Snapshot(
        tuple(SnapshotColumn(column.id, column.name) for column in columns),
        tuple(SnapshotRow(f"{i:032x}", values) for i, values in enumerate(rows, 1)),
    )
    return base, columns


def run(data, operation, limits=None, **params):
    return execute(
        PreviewRequest(
            dataset_id="d" * 32,
            version_id="e" * 32,
            operation=operation,
            parameters=params,
        ),
        *data,
        limits or Limits(),
    )


def condition(index, operator, value=None):
    return {"column_id": IDS[index], "operator": operator, "value": value}


def key(index, direction="asc", missing="last"):
    return {"column_id": IDS[index], "direction": direction, "missing": missing}


def identities(result):
    return [int(row.id, 16) for row in result.execution.snapshot.rows]


def test_drop_select_and_reorder_preserve_cells_and_identity():
    base = fixture(
        [("001", None, MISSING_FIELD), ("002", True, Decimal("1.20"))],
        ["text", "boolean", "decimal"],
    )
    for operation, selection, expected in (
        ("drop_columns", [IDS[1]], [0, 2]),
        ("drop_columns", [IDS[0], IDS[2]], [1]),
        ("select_columns", [IDS[2], IDS[0]], [0, 2]),
        ("reorder_columns", [IDS[2], IDS[0], IDS[1]], [2, 0, 1]),
    ):
        result = run(base, operation, column_ids=selection)
        assert identities(result) == [1, 2]
        assert result.changes.modified_cells == 0
        assert result.changes.affected_rows == 0
        assert [column.id for column in result.execution.columns] == [
            IDS[i] for i in expected
        ]
        assert [row.values for row in result.execution.snapshot.rows] == [
            tuple(row.values[i] for i in expected) for row in base[0].rows
        ]
        assert result.changes.column_order_changed == (operation == "reorder_columns")
        assert result.changes.removed_columns == 3 - len(expected)
    for operation in ["select_columns", "reorder_columns"]:
        assert not run(base, operation, column_ids=IDS).has_changes
    for operation, selection in (
        ("drop_columns", IDS),
        ("select_columns", []),
        ("reorder_columns", IDS[:2]),
        ("reorder_columns", [IDS[0], IDS[0], IDS[1]]),
        ("drop_columns", ["f" * 32]),
    ):
        with pytest.raises(ImportErrorResponse):
            run(base, operation, column_ids=selection)


def test_filter_and_or_keep_remove_and_missing_semantics():
    data = fixture(
        [
            (2, "North"),
            (11, "South"),
            (10, "north"),
            (None, "NA"),
            (MISSING_FIELD, ""),
            ("bad", "North"),
            (12, None),
        ],
        ["integer", "text"],
    )
    checks = [condition(0, "greater_or_equal", "10"), condition(1, "contains", "north")]
    filtered = run(data, "filter_rows", conditions=checks, combine="and", action="keep")
    assert identities(filtered) == [3]
    assert filtered.changes.modified_cells == 0
    assert not filtered.changes.row_order_changed
    assert filtered.execution.summary["Matching rows"] == 1
    assert all(example.kind == "row_removed" for example in filtered.examples)
    assert identities(
        run(data, "filter_rows", conditions=checks, combine="or", action="keep")
    ) == [1, 2, 3, 6, 7]
    assert identities(
        run(data, "filter_rows", conditions=checks, combine="or", action="remove")
    ) == [4, 5]
    assert identities(
        run(
            data,
            "filter_rows",
            conditions=[condition(0, "is_missing")],
            combine="and",
            action="keep",
        )
    ) == [4, 5]
    assert identities(
        run(
            data,
            "filter_rows",
            conditions=[condition(1, "equals", "")],
            combine="and",
            action="keep",
        )
    ) == [5]
    assert identities(
        run(
            data,
            "filter_rows",
            conditions=[condition(0, "less_or_equal", "10")],
            combine="and",
            action="keep",
        )
    ) == [1, 3]
    assert identities(
        run(
            data,
            "filter_rows",
            conditions=[condition(0, "not_equals", "10")],
            combine="and",
            action="keep",
        )
    ) == [1, 2, 7]
    never = [condition(0, "greater_than", "20")]
    assert not run(
        data, "filter_rows", conditions=never, combine="or", action="remove"
    ).has_changes
    empty = run(data, "filter_rows", conditions=never, combine="and", action="keep")
    assert empty.changes.after.rows == 0 and empty.changes.after.columns == 2
    with pytest.raises(ImportErrorResponse, match="operator"):
        run(
            data,
            "filter_rows",
            conditions=[condition(0, "contains", "2")],
            combine="and",
            action="keep",
        )
    with pytest.raises(ImportErrorResponse, match="valid value"):
        run(
            data,
            "filter_rows",
            conditions=[condition(0, "equals", "invalid")],
            combine="and",
            action="keep",
        )
    with pytest.raises(ImportErrorResponse, match="at most 1"):
        run(
            data,
            "filter_rows",
            replace(Limits(), transform_filter_conditions=1),
            conditions=checks,
            combine="and",
            action="keep",
        )


def test_sort_numeric_direction_ties_missing_and_invalid():
    data = fixture(
        [
            ("10", "z"),
            (2, "b"),
            (2, "A"),
            (2, "A"),
            ("bad", "z"),
            (MISSING_FIELD, "d"),
            (None, "c"),
            (Decimal("2.0"), "z"),
        ],
        ["decimal", "text"],
    )
    order = run(data, "sort_rows", keys=[key(0), key(1)])
    assert identities(order) == [3, 4, 2, 8, 1, 5, 7, 6]
    assert order.changes.modified_cells == 0 and order.changes.row_order_changed
    assert order.execution.summary["Rows moved"] == sum(
        a != b for a, b in enumerate(identities(order), 1)
    )
    assert len({example.row_id for example in order.examples}) == len(order.examples)
    assert identities(run(data, "sort_rows", keys=[key(0, "desc", "first")])) == [
        6,
        7,
        1,
        2,
        3,
        4,
        8,
        5,
    ]
    assert not run(
        (order.execution.snapshot, data[1]), "sort_rows", keys=[key(0), key(1)]
    ).has_changes
    with pytest.raises(ImportErrorResponse, match="only once"):
        run(data, "sort_rows", keys=[key(0), key(0)])
    with pytest.raises(ImportErrorResponse, match="at most 1"):
        run(
            data,
            "sort_rows",
            replace(Limits(), transform_sort_keys=1),
            keys=[key(0), key(1)],
        )


def test_sort_temporal_mixed_and_boolean():
    time = fixture(
        [
            ("2025-01-02T01:00:00Z",),
            ("2024-12-31T10:00:00",),
            (datetime(2025, 1, 1, tzinfo=UTC),),
            ("03/04/2024",),
            (None,),
        ],
        ["datetime"],
    )
    assert identities(run(time, "sort_rows", keys=[key(0, "desc")])) == [2, 1, 3, 4, 5]
    date_rows = fixture(
        [(date(2026, 1, 2),), ("2025-03-01",), ("31/12/2024",)], ["date"]
    )
    assert identities(run(date_rows, "sort_rows", keys=[key(0)])) == [2, 1, 3]
    mixed = fixture([("a",), (2,), ("B",), (True,), (None,), ("A",)], ["mixed"])
    assert identities(run(mixed, "sort_rows", keys=[key(0)])) == [4, 2, 6, 1, 3, 5]
    flags = fixture([("true",), (False,), (True,), ("no",)], ["boolean"])
    assert identities(run(flags, "sort_rows", keys=[key(0)])) == [2, 1, 3, 4]


def test_api_structural_apply_zero_rows_and_order_dependent_cleaning(tmp_path):
    with TestClient(create_app(tmp_path / "workspace")) as client:
        client.post(f"{API}/sessions", headers=MUTATION)
        original = b'[{"rank":3,"value":"c","old":"NA"},{"rank":2,"value":null},{"rank":1,"value":"a"}]'
        dataset = install(client, "ordered.json", original)
        store = client.app.state.import_store
        owner = store.owners[token(client)]
        path = owner.active.path
        v01 = path / "versions" / version(dataset) / "snapshot.jsonl"
        initial = v01.read_bytes()
        prefix = f"{API}/transformations"

        def scope(current):
            return {"dataset_id": current["id"], "version_id": version(current)}

        def preview(current, operation, parameters):
            response = client.post(
                f"{prefix}/preview",
                headers=MUTATION,
                json={
                    **scope(current),
                    "operation": operation,
                    "parameters": parameters,
                },
            )
            assert response.status_code == 200, response.text
            return response.json()

        def commit(current, operation, parameters):
            reviewed = preview(current, operation, parameters)
            response = client.post(
                f"{prefix}/apply",
                headers=MUTATION,
                json={**scope(current), "preview_id": reviewed["preview_id"]},
            )
            assert response.status_code == 200, response.text
            return response.json()["dataset"]

        start = query(client, dataset).json()
        rank, value, old = [item["id"] for item in start["columns"]]
        baseline = store.read_version(token(client), dataset["id"])
        assert (
            query(client, dataset, sort_column=rank, direction="asc").status_code == 200
        )
        assert query(client, dataset).json() == start
        one = commit(
            dataset,
            "sort_rows",
            {"keys": [{"column_id": rank, "direction": "asc", "missing": "last"}]},
        )
        sorted_base = store.read_version(token(client), dataset["id"])
        assert {row.id: exact_row(row.values) for row in baseline.rows} == {
            row.id: exact_row(row.values) for row in sorted_base.rows
        }
        assert [row.id for row in sorted_base.rows] == [
            row.id for row in reversed(baseline.rows)
        ]
        two = commit(one, "fill_missing", {"column_id": value, "method": "forward"})
        assert [
            item["cells"][1]["text"] for item in query(client, two).json()["rows"]
        ] == ["a", "a", "c"]
        pruned = preview(two, "drop_columns", {"column_ids": [old]})
        discard = client.post(
            f"{prefix}/discard",
            headers=MUTATION,
            json={**scope(two), "preview_id": pruned["preview_id"]},
        )
        assert discard.status_code == 204
        assert len(query(client, two).json()["columns"]) == 3
        three = commit(two, "drop_columns", {"column_ids": [old]})
        assert query(client, two).status_code == 409
        four = commit(
            three,
            "filter_rows",
            {
                "conditions": [
                    {"column_id": rank, "operator": "greater_than", "value": "10"}
                ],
                "action": "keep",
                "combine": "and",
            },
        )
        assert query(client, four).json()["matching_rows"] == 0
        for route in ("profile", "quality"):
            response = client.get(
                f"{API}/datasets/{dataset['id']}/{route}",
                params={"version_id": version(four)},
            )
            assert response.status_code == 200, response.text
            if route == "quality":
                assert response.json()["score"] is None
                assert old not in {
                    column["id"] for column in response.json()["columns"]
                }
        assert (
            path / "source"
        ).read_bytes() == original and v01.read_bytes() == initial
        assert len(store.versions.manifest(path).versions) == 5
