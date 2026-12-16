import re
from typing import Literal

from pydantic import Field, model_validator

from app.exploration.schemas import Identity
from app.exploration.values import exact_key, missing

from ..registry import column_position
from .common import (
    ColumnScope,
    Strict,
    Value,
    invalid,
    output,
    register,
    scoped,
    update_cells,
)

WHITESPACE = re.compile(r"\s{2,}")
TEXT_ACTIONS = {
    "trim": str.strip,
    "normalize_whitespace": lambda value: WHITESPACE.sub(" ", value),
    "lower": str.lower,
    "upper": str.upper,
    "title": str.title,
}


class Text(ColumnScope):
    method: Literal["trim", "normalize_whitespace", "lower", "upper", "title"]


def clean_text(params, base, columns):
    i = column_position(columns, params.column_id)
    text = [row.values[i] for row in base.rows if isinstance(row.values[i], str)]
    transform = TEXT_ACTIONS[params.method]
    rows, changed = update_cells(
        base, i, lambda _, value: transform(value) if isinstance(value, str) else value
    )
    return output(
        base,
        columns,
        rows,
        [i],
        {
            "Text cells in scope": len(text),
            "Cells changed": changed,
            "Non-text present cells skipped": sum(
                not missing(row.values[i]) and not isinstance(row.values[i], str)
                for row in base.rows
            ),
            "Distinct text before": len(set(text)),
            "Distinct text after": len(
                {row.values[i] for row in rows if isinstance(row.values[i], str)}
            ),
        },
        (
            "Case and space changes may alter meaningful identifiers, acronyms or names.",
        ),
        update=[i],
    )


class FindReplace(ColumnScope):
    method: Literal["exact", "substring"]
    source: Value
    replacement: Value
    case_sensitive: bool = True

    @model_validator(mode="after")
    def compatible_values(self):
        if self.method == "substring" and (
            self.source.kind != "text"
            or self.replacement.kind != "text"
            or not self.source.value
        ):
            raise ValueError(
                "Substring replacement requires non-empty search text and a text replacement."
            )
        if (
            self.method == "exact"
            and self.source.kind not in {self.replacement.kind, "null"}
            and self.replacement.kind != "null"
        ):
            raise ValueError("Choose a compatible stored representation.")
        return self


def find_replace(params, base, columns):
    i = column_position(columns, params.column_id)
    source, replacement = params.source.stored(), params.replacement.stored()
    literal = (
        re.compile(re.escape(source), 0 if params.case_sensitive else re.IGNORECASE)
        if params.method == "substring"
        else None
    )
    if params.method == "exact" and source is None and replacement is not None:
        raise invalid("Use the missing-value operation to replace nulls.")
    occurrences = 0

    def change(_row, value):
        nonlocal occurrences
        if literal:
            if not isinstance(value, str):
                return value
            total = sum(1 for _ in literal.finditer(value))
            if len(value) + total * (len(replacement) - len(source)) > 65_536:
                raise invalid("A replacement would exceed the cell length limit.")
            occurrences += total
            return literal.sub(lambda _: replacement, value) if total else value
        if (
            not params.case_sensitive
            and isinstance(source, str)
            and isinstance(value, str)
        ):
            match = source.casefold() == value.casefold()
        else:
            match = exact_key(source) == exact_key(value)
        occurrences += int(match)
        return replacement if match else value

    rows, changed = update_cells(base, i, change)
    return output(
        base,
        columns,
        rows,
        [i],
        {"Cells changed": changed, "Occurrences matched": occurrences},
        (
            "A typed null replacement creates explicit nulls. Absent fields are preserved.",
        ),
        update=[i],
    )


class Mapping(Strict):
    source_row_id: Identity | None = None
    source_text: str | None = Field(default=None, max_length=4096)
    target: Value

    @model_validator(mode="after")
    def single_source(self):
        if (self.source_row_id is None) == (self.source_text is None):
            raise ValueError("Choose one exact source label or a legacy row reference.")
        return self


class Categories(ColumnScope):
    mappings: list[Mapping] = Field(min_length=1, max_length=100)


def categories(params, base, columns):
    i = column_position(columns, params.column_id)
    legacy_ids = {
        entry.source_row_id for entry in params.mappings if entry.source_row_id
    }
    originals = {row.id: row.values[i] for row in base.rows if row.id in legacy_ids}
    mappings = {}
    labels = {}
    for entry in params.mappings:
        original = (
            entry.source_text
            if entry.source_row_id is None
            else originals.get(entry.source_row_id)
        )
        if (
            not isinstance(original, str)
            or entry.target.kind != "text"
            or not entry.target.value
        ):
            raise invalid(
                "Category mapping requires stored text labels and text targets."
            )
        if original in mappings:
            raise invalid("Choose each source category once.")
        mappings[original] = entry.target.stored()
        labels[original] = 0

    def change(_row, value):
        key = exact_key(value)
        if key in mappings:
            labels[key] += 1
            return mappings[key]
        return value

    rows, changed = update_cells(base, i, change)
    if any(count == 0 for count in labels.values()):
        raise invalid("Choose source categories from the active version.")
    before = len(
        {exact_key(row.values[i]) for row in base.rows if not missing(row.values[i])}
    )
    after = len(
        {exact_key(row.values[i]) for row in rows if not missing(row.values[i])}
    )
    return output(
        base,
        columns,
        rows,
        [i],
        {
            "Cells changed": changed,
            "Distinct labels before": before,
            "Distinct labels after": after,
            "Mappings": [
                {
                    "Source": str(key)[:160],
                    "Target": str(value)[:160],
                    "Affected": labels[key],
                }
                for key, value in mappings.items()
            ],
        },
        ("Mapping merges previously distinct labels.",) if after < before else (),
        update=[i],
    )


OPERATIONS = (
    register(
        "clean_text",
        "Clean text",
        "Text cleaning",
        "Change compatible stored text values.",
        Text,
        scoped,
        clean_text,
    ),
    register(
        "find_replace",
        "Find and replace",
        "Text cleaning",
        "Replace exact stored values or literal text substrings.",
        FindReplace,
        scoped,
        find_replace,
    ),
    register(
        "map_categories",
        "Map category labels",
        "Categories",
        "Apply explicit mappings simultaneously to stored text labels.",
        Categories,
        scoped,
        categories,
    ),
)
