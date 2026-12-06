from itertools import islice
from typing import Literal

from pydantic import Field, model_validator

from app.exploration.rows import filter_predicate, sort_rows
from app.exploration.schemas import ExplorerColumn, Identity
from app.exploration.values import display
from app.ingestion.validation import Limits
from app.quality.detectors import identifier_name
from app.storage.snapshots import Snapshot

from ..cleaning.common import Strict, indexes, invalid
from ..comparison import EXAMPLES
from ..registry import Execution, Operation, column_position
from ..schemas import ChangeExample, EvidenceContext, OperationInfo, OperationTarget

FilterOperator = Literal[
    "equals",
    "not_equals",
    "contains",
    "greater_than",
    "greater_or_equal",
    "less_than",
    "less_or_equal",
    "is_missing",
    "is_not_missing",
]
OPERATOR_NAMES = {
    "equals": "Equals",
    "not_equals": "Not equals",
    "contains": "Contains",
    "greater_than": "Greater than",
    "greater_or_equal": "Greater than or equal to",
    "less_than": "Less than",
    "less_or_equal": "Less than or equal to",
    "is_missing": "Is missing",
    "is_not_missing": "Is not missing",
}


class Condition(Strict):
    column_id: Identity
    operator: FilterOperator
    value: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def complete(self):
        requires_value = self.operator not in ("is_missing", "is_not_missing")
        if requires_value != (self.value is not None) or (
            self.operator == "contains" and not self.value
        ):
            raise ValueError("Enter a comparison value only for value-based operators.")
        return self


class Filter(Strict):
    conditions: list[Condition] = Field(min_length=1, max_length=32)
    combine: Literal["and", "or"]
    action: Literal["keep", "remove"]


class SortKey(Strict):
    column_id: Identity
    direction: Literal["asc", "desc"]
    missing: Literal["first", "last"]


class Sort(Strict):
    keys: list[SortKey] = Field(min_length=1, max_length=16)


def filter_limit(params: Filter, limits: Limits) -> None:
    if len(params.conditions) > limits.transform_filter_conditions:
        raise invalid(
            f"Use at most {limits.transform_filter_conditions} filter conditions."
        )


def sort_limit(params: Sort, limits: Limits) -> None:
    if len(params.keys) > limits.transform_sort_keys:
        raise invalid(f"Use at most {limits.transform_sort_keys} sort keys.")


def filter_indexes(params: Filter, columns: list[ExplorerColumn]) -> list[int]:
    return [
        column_position(columns, condition.column_id) for condition in params.conditions
    ]


def validate_filter(params: Filter, columns: list[ExplorerColumn]) -> None:
    filter_indexes(params, columns)


def validate_sort(params: Sort, columns: list[ExplorerColumn]) -> None:
    indexes(columns, [key.column_id for key in params.keys])


def targets(
    columns: list[ExplorerColumn], selected: list[int]
) -> list[OperationTarget]:
    return [
        OperationTarget(
            column_id=columns[i].id,
            before_name=columns[i].name,
            after_name=columns[i].name,
            logical_type=columns[i].logical_type,
        )
        for i in dict.fromkeys(selected)
    ]


def context_column(columns: list[ExplorerColumn], selected: int) -> int | None:
    return next(
        (
            i
            for i, column in enumerate(columns)
            if i != selected and identifier_name(column.name)
        ),
        None,
    )


def filter_rows(
    params: Filter, base: Snapshot, columns: list[ExplorerColumn]
) -> Execution:
    selected = filter_indexes(params, columns)
    checks = [
        (
            i,
            filter_predicate(
                columns[i].logical_type, condition.operator, condition.value
            ),
        )
        for i, condition in zip(selected, params.conditions, strict=True)
    ]
    aggregate = all if params.combine == "and" else any
    keep_match = params.action == "keep"
    retained = []
    matching = 0
    examples = []
    first = selected[0]
    context = context_column(columns, first)
    for position, row in enumerate(base.rows, 1):
        match = aggregate(predicate(row.values[index]) for index, predicate in checks)
        matching += match
        if match == keep_match:
            retained.append(row)
        elif len(examples) < EXAMPLES:
            examples.append(
                ChangeExample(
                    kind="row_removed",
                    row_id=row.id,
                    position=position,
                    column_id=columns[first].id,
                    before=display(row.values[first]),
                    context=None
                    if context is None
                    else EvidenceContext(
                        column_id=columns[context].id,
                        value=display(row.values[context]),
                    ),
                )
            )
    return Execution(
        Snapshot(base.columns, tuple(retained)),
        columns,
        targets(columns, selected),
        (
            "Rows excluded by the filter will be absent from the resulting active version. Earlier versions remain available during workspace retention.",
        ),
        {
            "Original rows": len(base.rows),
            "Matching rows": matching,
            "Rows removed": len(base.rows) - len(retained),
            "Rows remaining": len(retained),
            "Rule": f"{params.action.capitalize()} matching · {params.combine.upper()}",
            "Filter conditions": [
                {
                    "Column": columns[i].name,
                    "Operator": OPERATOR_NAMES[condition.operator],
                    "Value": condition.value,
                }
                for i, condition in zip(selected, params.conditions, strict=True)
            ],
        },
        tuple(examples),
    )


def order_rows(
    params: Sort, base: Snapshot, columns: list[ExplorerColumn]
) -> Execution:
    selected = indexes(columns, [key.column_id for key in params.keys])
    ordered = list(base.rows)
    for i, key in reversed(list(zip(selected, params.keys, strict=True))):
        ordered = sort_rows(
            ordered,
            i,
            columns[i].logical_type,
            key.direction == "desc",
            missing_first=key.missing == "first",
        )
    original = {row.id: index for index, row in enumerate(base.rows, 1)}
    moved = sum(index != original[row.id] for index, row in enumerate(ordered, 1))
    key_column = selected[0]
    context = context_column(columns, key_column)
    examples = tuple(
        ChangeExample(
            kind="row_order",
            row_id=row.id,
            position=original[row.id],
            column_id=columns[key_column].id,
            before=display(original[row.id]),
            after=display(index),
            context=EvidenceContext(
                column_id=columns[context if context is not None else key_column].id,
                value=display(
                    row.values[context if context is not None else key_column]
                ),
            ),
        )
        for index, row in islice(
            (
                (index, row)
                for index, row in enumerate(ordered, 1)
                if index != original[row.id]
            ),
            EXAMPLES,
        )
    )
    return Execution(
        Snapshot(base.columns, tuple(ordered)),
        columns,
        targets(columns, selected),
        (
            "Future forward and backward fill use this committed order. Stored cell values are preserved.",
        ),
        {
            "Rows moved": moved,
            "Rows retained": len(ordered),
            "Sort keys": [
                {
                    "Priority": rank,
                    "Column": columns[i].name,
                    "Direction": "Ascending"
                    if key.direction == "asc"
                    else "Descending",
                    "Missing values": "First" if key.missing == "first" else "Last",
                }
                for rank, (i, key) in enumerate(
                    zip(selected, params.keys, strict=True), 1
                )
            ],
        },
        examples,
    )


OPERATIONS = (
    Operation(
        OperationInfo(
            id="filter_rows",
            name="Filter rows",
            category="transform",
            group="Rows",
            description="Keep or remove matching rows from the active dataset.",
            schema_version=1,
            parameter_schema=Filter.model_json_schema(),
            input_requirements="Active column IDs and typed conditions.",
            preconditions=["Choose whether to keep or remove matches."],
            effects=["rows"],
            warnings=[],
            destructive=True,
        ),
        Filter,
        validate_filter,
        filter_rows,
        filter_limit,
    ),
    Operation(
        OperationInfo(
            id="sort_rows",
            name="Sort rows",
            category="transform",
            group="Ordering",
            description="Commit a stable order using one or more prioritized sort keys.",
            schema_version=1,
            parameter_schema=Sort.model_json_schema(),
            input_requirements="Unique active column IDs.",
            preconditions=["Order keys from highest to lowest priority."],
            effects=["ordering"],
            warnings=[],
            destructive=False,
        ),
        Sort,
        validate_sort,
        order_rows,
        sort_limit,
    ),
)
