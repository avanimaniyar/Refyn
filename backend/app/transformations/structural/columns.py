from typing import Literal

from pydantic import Field

from app.exploration.schemas import ExplorerColumn, Identity
from app.storage.snapshots import Snapshot, SnapshotRow

from ..cleaning.common import Strict, indexes, invalid
from ..registry import Execution, Operation
from ..schemas import OperationInfo, OperationTarget


class ColumnSelection(Strict):
    column_ids: list[Identity] = Field(min_length=1, max_length=100)


def validate_projection(params: ColumnSelection, columns: list[ExplorerColumn]) -> None:
    indexes(columns, params.column_ids)


def validate_drop(params: ColumnSelection, columns: list[ExplorerColumn]) -> None:
    validate_projection(params, columns)
    if len(params.column_ids) == len(columns):
        raise invalid("At least one column must remain in the active dataset.")


def validate_reorder(params: ColumnSelection, columns: list[ExplorerColumn]) -> None:
    validate_projection(params, columns)
    if len(params.column_ids) != len(columns):
        raise invalid("Include every active column exactly once.")


def project(
    base: Snapshot, columns: list[ExplorerColumn], order: list[int], *, reorder: bool
) -> Execution:
    metadata = [columns[index] for index in order]
    positions = {index: position for position, index in enumerate(order, 1)}
    original = list(range(len(columns)))
    rows = (
        base.rows
        if order == original
        else tuple(
            SnapshotRow(row.id, tuple(row.values[index] for index in order))
            for row in base.rows
        )
    )
    removed = [index for index in original if index not in positions]
    details = [
        {
            "Column": columns[index].name,
            "Type": columns[index].logical_type,
            "Before": index + 1,
            "After": positions.get(index),
        }
        for index in [*order, *removed]
    ]
    targets = [
        OperationTarget(
            column_id=column.id,
            before_name=column.name,
            after_name=column.name if index in positions else None,
            logical_type=column.logical_type,
        )
        for index, column in enumerate(columns)
    ]
    summary = {
        "Columns before": len(columns),
        "Columns after": len(order),
        "Rows retained": len(rows),
        "Column layout": details,
    }
    if reorder:
        summary["Moved columns"] = sum(
            index + 1 != position for index, position in positions.items()
        )
    else:
        summary["Columns removed"] = len(removed)
    return Execution(
        Snapshot(tuple(base.columns[index] for index in order), rows),
        metadata,
        targets,
        ("Stored values and row identities are preserved.",)
        if reorder
        else (
            "Removed columns will be absent from the resulting active version. Earlier versions keep their columns during workspace retention.",
        ),
        summary,
    )


def drop(
    params: ColumnSelection, base: Snapshot, columns: list[ExplorerColumn]
) -> Execution:
    discarded = set(indexes(columns, params.column_ids))
    return project(
        base,
        columns,
        [index for index in range(len(columns)) if index not in discarded],
        reorder=False,
    )


def select(
    params: ColumnSelection, base: Snapshot, columns: list[ExplorerColumn]
) -> Execution:
    retained = set(indexes(columns, params.column_ids))
    return project(
        base,
        columns,
        [index for index in range(len(columns)) if index in retained],
        reorder=False,
    )


def reorder(
    params: ColumnSelection, base: Snapshot, columns: list[ExplorerColumn]
) -> Execution:
    return project(base, columns, indexes(columns, params.column_ids), reorder=True)


def column_operation(
    key, name, description, validate, execute, *, destructive=False, ordering=False
):
    effects: list[Literal["columns", "ordering"]] = (
        ["columns", "ordering"] if ordering else ["columns"]
    )
    return Operation(
        OperationInfo(
            id=key,
            name=name,
            category="transform",
            group="Columns",
            description=description,
            schema_version=1,
            parameter_schema=ColumnSelection.model_json_schema(),
            input_requirements="Stable column IDs from the active version.",
            preconditions=["Choose columns explicitly and review the candidate."],
            effects=effects,
            warnings=[],
            destructive=destructive,
        ),
        ColumnSelection,
        validate,
        execute,
    )


OPERATIONS = (
    column_operation(
        "drop_columns",
        "Drop columns",
        "Remove the selected columns from the active version.",
        validate_drop,
        drop,
        destructive=True,
    ),
    column_operation(
        "select_columns",
        "Select columns",
        "Keep only the selected columns in their current relative order.",
        validate_projection,
        select,
        destructive=True,
    ),
    column_operation(
        "reorder_columns",
        "Reorder columns",
        "Set the position of every column in the active version.",
        validate_reorder,
        reorder,
        ordering=True,
    ),
)
