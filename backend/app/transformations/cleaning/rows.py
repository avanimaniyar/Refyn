from collections import Counter
from dataclasses import replace
from decimal import Decimal
from typing import Literal

from pydantic import Field, model_validator

from app.exploration.schemas import Identity
from app.exploration.values import NUMERICAL, binary64, display, exact_key, exact_row
from app.quality.detectors import detect_column, identifier_name

from ..comparison import EXAMPLES
from ..registry import column_position
from ..schemas import ChangeExample, EvidenceContext
from .common import (
    ColumnScope,
    Strict,
    Value,
    indexes,
    invalid,
    numeric_result,
    output,
    register,
    update_cells,
)


class Duplicates(Strict):
    scope: Literal["full", "selected"]
    column_ids: list[Identity] = Field(default_factory=list, max_length=100)
    keep: Literal["first", "last"]

    @model_validator(mode="after")
    def selected_scope(self):
        if (self.scope == "selected") != bool(self.column_ids):
            raise ValueError("Select columns only for a selected-column scope.")
        return self


def validate_duplicates(params, columns):
    indexes(columns, params.column_ids)


def duplicates(params, base, columns):
    selected = (
        indexes(columns, params.column_ids)
        if params.column_ids
        else list(range(len(columns)))
    )
    keys = [
        exact_row(row.values)
        if params.scope == "full"
        else tuple(exact_key(row.values[i]) for i in selected)
        for row in base.rows
    ]
    groups = Counter(keys)
    retained = {}
    for position, key in enumerate(keys):
        if params.keep == "last" or key not in retained:
            retained[key] = position
    rows = tuple(
        row
        for position, (row, key) in enumerate(zip(base.rows, keys, strict=True))
        if retained[key] == position
    )
    removed = len(base.rows) - len(rows)
    result = output(
        base,
        columns,
        rows,
        selected,
        {
            "Duplicate groups": sum(count > 1 for count in groups.values()),
            "Duplicate excess": removed,
            "Rows removed": removed,
            "Rows remaining": len(rows),
            "Keep": params.keep,
        },
        (
            "First and last follow committed row order.",
            "Rows matching the selected columns can contain different, valid information elsewhere.",
        ),
    )
    if params.scope == "full":
        return result
    other = sorted(set(range(len(columns))) - set(selected))
    examples = []
    for position, key in enumerate(keys):
        keep = retained[key]
        if position == keep:
            continue
        for i in other:
            removed_value, retained_value = (
                base.rows[position].values[i],
                base.rows[keep].values[i],
            )
            if exact_key(removed_value) != exact_key(retained_value):
                examples.append(
                    ChangeExample(
                        kind="duplicate_difference",
                        position=position + 1,
                        row_id=base.rows[position].id,
                        column_id=columns[i].id,
                        before=display(removed_value),
                        after=display(retained_value),
                    )
                )
                if len(examples) == EXAMPLES:
                    return replace(result, examples=tuple(examples))
    return replace(result, examples=tuple(examples))


class Outliers(ColumnScope):
    method: Literal["iqr", "zscore"]
    treatment: Literal["remove", "cap", "replace"]
    scope: Literal["selected", "all"]
    row_ids: list[Identity] = Field(default_factory=list, max_length=250)
    replacement: Value | None = None

    @model_validator(mode="after")
    def explicit_scope(self):
        if (self.scope == "selected") != bool(self.row_ids) or len(
            set(self.row_ids)
        ) != len(self.row_ids):
            raise ValueError(
                "Choose each flagged row once, or explicitly select all flagged rows."
            )
        if (self.treatment == "replace") != (self.replacement is not None):
            raise ValueError("Only replacement treatment requires a replacement value.")
        return self


def validate_outliers(params, columns):
    i = column_position(columns, params.column_id)
    if columns[i].logical_type not in NUMERICAL:
        raise invalid("Choose a numerical column.")
    if params.replacement and params.replacement.kind != "number":
        raise invalid("Enter a numerical replacement.")


def assessment(base, i, column, method):
    return next(
        item
        for item in detect_column(base.rows, i, column).outliers
        if item.metric.method == method
    )


def outliers(params, base, columns):
    i = column_position(columns, params.column_id)
    assessed = assessment(base, i, columns[i], params.method)
    metric = assessed.metric
    if not metric.applicable:
        raise invalid(metric.reason or "This method is unavailable.")
    flagged = {row.id for row in assessed.rows}
    selected = set(params.row_ids) if params.scope == "selected" else flagged
    if not selected <= flagged:
        raise invalid(
            "Every selected row must be flagged by this method in this version."
        )
    warnings = (
        "Statistical extremes may be legitimate. Treatment can change the distribution.",
    )
    summary = {
        "Flagged by method": len(flagged),
        "Selected": len(selected),
        "Method": params.method,
        "Lower bound": metric.lower,
        "Upper bound": metric.upper,
    }
    if params.treatment == "remove":
        rows = tuple(row for row in base.rows if row.id not in selected)
        summary["Rows removed"] = len(selected)
        result = output(
            base,
            columns,
            rows,
            [i],
            summary,
            (*warnings, "Removal discards every value in the selected rows."),
        )
        identifier = next(
            (
                index
                for index, column in enumerate(columns)
                if index != i and identifier_name(column.name)
            ),
            None,
        )
        examples = []
        for position, row in enumerate(base.rows, 1):
            if row.id in selected:
                context = (
                    None
                    if identifier is None
                    else EvidenceContext(
                        column_id=columns[identifier].id,
                        value=display(row.values[identifier]),
                    )
                )
                examples.append(
                    ChangeExample(
                        kind="row_removed",
                        row_id=row.id,
                        position=position,
                        column_id=columns[i].id,
                        before=display(row.values[i]),
                        context=context,
                    )
                )
                if len(examples) == EXAMPLES:
                    break
        return replace(result, examples=tuple(examples))
    replacement = params.replacement.stored() if params.replacement else None

    def change(row, value):
        if row.id not in selected:
            return value
        if params.treatment == "replace":
            return str(replacement) if isinstance(value, str) else replacement
        number = binary64(value)
        bound = (
            metric.lower
            if metric.lower is not None and number < metric.lower
            else (
                metric.upper
                if metric.upper is not None and number > metric.upper
                else None
            )
        )
        if bound is None:
            raise invalid(
                "The required cap is unavailable at finite numerical precision."
            )
        return numeric_result(Decimal(str(bound)), text=isinstance(value, str))

    rows, changed = update_cells(base, i, change)
    summary["Values changed"] = changed
    return output(base, columns, rows, [i], summary, warnings, update=[i])


OPERATIONS = (
    register(
        "remove_duplicates",
        "Remove duplicate rows",
        "Duplicates",
        "Compare an entire row or explicitly selected columns.",
        Duplicates,
        validate_duplicates,
        duplicates,
        destructive=True,
        effects=("rows",),
    ),
    register(
        "treat_outliers",
        "Treat potential outliers",
        "Outliers",
        "Review a version-bound numerical assessment and select a treatment.",
        Outliers,
        validate_outliers,
        outliers,
        destructive=True,
        effects=("rows", "values", "types"),
    ),
)
