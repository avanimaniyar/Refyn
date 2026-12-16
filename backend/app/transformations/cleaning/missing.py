from collections import Counter
from decimal import Decimal, Inexact, localcontext
from fractions import Fraction
from typing import Literal

from pydantic import Field, model_validator

from app.exploration.schemas import Identity
from app.exploration.values import (
    NUMERICAL,
    binary64,
    exact_key,
    missing,
    number_value,
    text_value,
)
from app.quality.detectors import identifier_name

from ..registry import column_position
from ..selectors import portable_value
from .common import (
    ColumnScope,
    Strict,
    Value,
    indexes,
    invalid,
    numeric_result,
    output,
    register,
    scoped,
    update_cells,
)


class Fill(ColumnScope):
    method: Literal["mean", "median", "mode", "custom", "forward", "backward"]
    replacement: Value | None = None
    mode_row_id: Identity | None = None
    mode_value: str | None = Field(default=None, max_length=4096)
    allow_rounding: bool = False

    @model_validator(mode="after")
    def method_parameters(self):
        if (self.method == "custom") != (self.replacement is not None):
            raise ValueError("Custom fill requires a replacement.")
        if self.mode_row_id and self.mode_value is not None:
            raise ValueError("Choose either an exact value or a row reference.")
        if (self.mode_row_id or self.mode_value is not None) and self.method != "mode":
            raise ValueError("A mode choice is only valid with mode.")
        if self.allow_rounding and self.method not in ("mean", "median"):
            raise ValueError(
                "Rounding applies only to calculated numerical replacements."
            )
        return self


def validate_fill(params, columns):
    i = column_position(columns, params.column_id)
    if params.method in ("mean", "median") and columns[i].logical_type not in NUMERICAL:
        raise invalid("Mean and median require a numerical column.")
    if params.method != "custom" and identifier_name(columns[i].name):
        raise invalid(
            "Choose an explicitly specified replacement for an identifier-like column."
        )


def computed(params, rows, i):
    present = [(row, row.values[i]) for row in rows if not missing(row.values[i])]
    if params.method == "mode":
        counts = Counter(exact_key(value) for _, value in present)
        if not counts:
            raise invalid("There are no present values to calculate a mode.")
        peak = max(counts.values())
        modes = {key for key, total in counts.items() if total == peak}
        if params.mode_value is not None:
            for _, value in present:
                if (
                    exact_key(value) in modes
                    and portable_value(value) == params.mode_value
                ):
                    return value, ()
            raise invalid("Choose one of the exact most-frequent stored values.")
        if params.mode_row_id:
            selected = next(
                (
                    value
                    for row, value in present
                    if row.id == params.mode_row_id and exact_key(value) in modes
                ),
                None,
            )
            if selected is None:
                raise invalid("Choose a row representing one of the tied modes.")
            return selected, ()
        if len(modes) > 1:
            raise invalid(
                "Several values tie for the mode. Choose a most frequent value."
            )
        return next(value for _, value in present if exact_key(value) in modes), ()
    numbers = sorted(
        Fraction(decimal)
        for _, value in present
        if binary64(value) is not None
        and (decimal := number_value(value)) is not None
        and abs(decimal.as_tuple().exponent) <= 4096
    )
    if not numbers:
        raise invalid("There are no compatible finite numerical observations.")
    middle = len(numbers) // 2
    if params.method == "mean":
        precise = sum(numbers) / len(numbers)
    else:
        precise = (
            numbers[middle]
            if len(numbers) % 2
            else (numbers[middle - 1] + numbers[middle]) / 2
        )
    with localcontext() as context:
        context.prec = 4096
        decimal = Decimal(precise.numerator) / Decimal(precise.denominator)
        rounded = context.flags[Inexact]
    if rounded and not params.allow_rounding:
        raise invalid(
            "This result requires rounding. Allow 34 significant digits or choose another method."
        )
    if rounded:
        with localcontext() as context:
            context.prec = 34
            decimal = Decimal(precise.numerator) / Decimal(precise.denominator)
    if binary64(decimal) is None:
        raise invalid(
            "The numerical result would overflow or underflow in the supported analytical range."
        )
    value = numeric_result(
        decimal, text=all(isinstance(value, str) for _, value in present)
    )
    return value, (
        "The calculated replacement was rounded to 34 significant digits.",
    ) if rounded else ()


def fill(params, base, columns):
    i = column_position(columns, params.column_id)
    before = sum(missing(row.values[i]) for row in base.rows)
    warnings = ()
    replacement = None
    if before == 0:
        return output(
            base,
            columns,
            base.rows,
            [i],
            {"Missing before": 0, "Values filled": 0, "Missing remaining": 0},
        )
    if params.method in ("forward", "backward"):
        ordered = base.rows if params.method == "forward" else reversed(base.rows)
        replacements = {}
        previous = None
        for row in ordered:
            value = row.values[i]
            if missing(value):
                if previous is not None:
                    replacements[row.id] = previous
            else:
                previous = value
        rows, _ = update_cells(
            base, i, lambda row, value: replacements.get(row.id, value)
        )
        warnings = (
            "Uses committed row order. Edge gaps without a neighboring value are preserved.",
        )
    else:
        if params.replacement:
            replacement = params.replacement.stored()
            kind = columns[i].logical_type
            if replacement is not None and (
                (kind in NUMERICAL and params.replacement.kind != "number")
                or (kind == "boolean" and params.replacement.kind != "boolean")
                or (
                    kind in {"text", "categorical"}
                    and params.replacement.kind != "text"
                )
                or kind in {"date", "datetime"}
            ):
                raise invalid(
                    "The replacement representation is incompatible with this column."
                )
            if (
                kind in NUMERICAL
                and replacement is not None
                and all(
                    isinstance(row.values[i], str)
                    for row in base.rows
                    if not missing(row.values[i])
                )
            ):
                replacement = text_value(replacement)
        else:
            replacement, warnings = computed(params, base.rows, i)
        rows, _ = update_cells(
            base, i, lambda _row, value: replacement if missing(value) else value
        )
    remaining = sum(missing(row.values[i]) for row in rows)
    summary = {
        "Missing before": before,
        "Values filled": before - remaining,
        "Missing remaining": remaining,
    }
    if replacement is not None:
        summary["Replacement"] = text_value(replacement)[:160]
    return output(base, columns, rows, [i], summary, warnings, update=[i])


class RemoveMissing(Strict):
    column_ids: list[Identity] = Field(min_length=1, max_length=100)
    match: Literal["any", "all"]


def validate_remove(params, columns):
    indexes(columns, params.column_ids)


def remove_missing(params, base, columns):
    selected = indexes(columns, params.column_ids)
    predicate = any if params.match == "any" else all
    rows = tuple(
        row
        for row in base.rows
        if not predicate(missing(row.values[i]) for i in selected)
    )
    return output(
        base,
        columns,
        rows,
        selected,
        {
            "Rows removed": len(base.rows) - len(rows),
            "Rows remaining": len(rows),
            "Missing scope": params.match,
        },
        ("Removed rows can contain useful information in other columns.",),
    )


class Placeholder(ColumnScope):
    match: Literal["empty", "whitespace", "literal"]
    value: str = Field(default="", max_length=4096)
    case_sensitive: bool = True

    @model_validator(mode="after")
    def explicit_value(self):
        if self.match == "literal" and not self.value:
            raise ValueError("Enter a non-empty literal.")
        if self.match != "literal" and self.value:
            raise ValueError("A literal value is only used in literal matching.")
        return self


def placeholders(params, base, columns):
    i = column_position(columns, params.column_id)
    literal = params.value if params.case_sensitive else params.value.casefold()

    def change(_row, value):
        if not isinstance(value, str):
            return value
        match = (
            not value
            if params.match == "empty"
            else bool(value) and not value.strip()
            if params.match == "whitespace"
            else (value if params.case_sensitive else value.casefold()) == literal
        )
        return None if match else value

    rows, changed = update_cells(base, i, change)
    return output(
        base,
        columns,
        rows,
        [i],
        {"Converted to explicit null": changed},
        (
            "Only the chosen text representation is converted. Existing absent fields are preserved.",
        ),
        update=[i],
    )


OPERATIONS = (
    register(
        "fill_missing",
        "Fill missing values",
        "Missing values",
        "Fill explicit nulls and absent fields.",
        Fill,
        validate_fill,
        fill,
    ),
    register(
        "remove_missing_rows",
        "Remove rows with missing values",
        "Missing values",
        "Remove rows using an explicit missing-column scope.",
        RemoveMissing,
        validate_remove,
        remove_missing,
        destructive=True,
        effects=("rows",),
    ),
    register(
        "convert_placeholders",
        "Convert selected text to null",
        "Missing values",
        "Convert an explicitly matched text representation into null.",
        Placeholder,
        scoped,
        placeholders,
        destructive=True,
    ),
)
