from collections.abc import Callable
from itertools import chain

from app.ingestion.validation import ImportErrorResponse
from app.storage.snapshots import Snapshot, SnapshotRow

from .schemas import ExplorerColumn, PageRow, RowsPage, RowsQuery
from .values import (
    NUMERICAL,
    TEMPORAL,
    aware,
    boolean_value,
    date_value,
    display,
    missing,
    number_value,
    text_value,
)


def position(index: dict[str, int], column_id: str) -> int:
    if column_id not in index:
        raise ImportErrorResponse(
            404, "COLUMN_NOT_FOUND", "This column is unavailable in the active version."
        )
    return index[column_id]


def typed_value(value: object, kind: str):
    if kind in NUMERICAL:
        return number_value(value)
    if kind in TEMPORAL:
        return date_value(value, kind)
    if kind == "boolean":
        return boolean_value(value)
    return value if isinstance(value, str) else None


def filter_predicate(
    kind: str, operator: str, query: str | None
) -> Callable[[object], bool]:
    if operator == "is_missing":
        return missing
    if operator == "is_not_missing":
        return lambda value: not missing(value)
    typed = kind in NUMERICAL | TEMPORAL | {"boolean"}
    if operator == "contains" and not typed and query is not None:
        needle = query.casefold()
        return lambda value: (
            not missing(value) and needle in text_value(value).casefold()
        )
    if (
        operator in {"greater_than", "greater_or_equal", "less_than", "less_or_equal"}
        and kind not in NUMERICAL | TEMPORAL
    ) or operator == "contains":
        raise ImportErrorResponse(
            422,
            "FILTER_OPERATOR",
            "This operator is not supported for the selected column.",
        )
    target = typed_value(query, kind)
    if target is None:
        raise ImportErrorResponse(
            422, "FILTER_VALUE", "Enter a valid value for the selected column type."
        )

    def matches(value: object) -> bool:
        parsed = typed_value(value, kind)
        if parsed is None or (kind in TEMPORAL and aware(parsed) != aware(target)):
            return False
        match operator:
            case "equals":
                return parsed == target
            case "not_equals":
                return parsed != target
            case "greater_than":
                return parsed > target
            case "greater_or_equal":
                return parsed >= target
            case "less_than":
                return parsed < target
            case "less_or_equal":
                return parsed <= target
        return False

    return matches


def sort_rows(
    rows: list[SnapshotRow],
    index: int,
    kind: str,
    descending: bool,
    *,
    missing_first: bool = False,
) -> list[SnapshotRow]:
    valid, aware_dates, invalid, absent = [], [], [], []
    for row in rows:
        value = row.values[index]
        if missing(value):
            absent.append(row)
            continue
        if kind in NUMERICAL | TEMPORAL | {"boolean"}:
            comparable = typed_value(value, kind)
            if comparable is None:
                invalid.append(row)
            elif kind in TEMPORAL and aware(comparable):
                aware_dates.append((comparable, row))
            else:
                valid.append((comparable, row))
        else:
            text = text_value(value)
            valid.append(((type(value).__name__, text.casefold(), text), row))
    valid.sort(key=lambda entry: entry[0], reverse=descending)
    aware_dates.sort(key=lambda entry: entry[0], reverse=descending)
    ordered = [row for _, row in chain(valid, aware_dates)] + invalid
    return absent + ordered if missing_first else ordered + absent


def paginate(
    dataset_id: str,
    snapshot: Snapshot,
    columns: list[ExplorerColumn],
    query: RowsQuery,
    *,
    presliced_total: int | None = None,
    issue_rows: tuple[SnapshotRow, ...] | None = None,
) -> RowsPage:
    index = {column.id: offset for offset, column in enumerate(columns)}
    projected = (
        [position(index, key) for key in query.columns]
        if query.columns
        else list(range(len(columns)))
    )
    filter_index = position(index, query.filter_column) if query.filter_column else None
    predicate = (
        filter_predicate(
            columns[filter_index].logical_type, query.operator, query.value
        )
        if filter_index is not None
        else None
    )
    sort_index = position(index, query.sort_column) if query.sort_column else None
    needle = query.search.strip().casefold()
    rows = [
        row
        for row in (snapshot.rows if issue_rows is None else issue_rows)
        if (predicate is None or predicate(row.values[filter_index]))
        and (
            not needle
            or any(
                needle in text_value(value).casefold()
                for value in row.values
                if not missing(value)
            )
        )
    ]
    if sort_index is not None:
        rows = sort_rows(
            rows,
            sort_index,
            columns[sort_index].logical_type,
            query.direction == "desc",
        )
    start = (query.page - 1) * query.page_size if presliced_total is None else 0
    return RowsPage(
        dataset_id=dataset_id,
        version_id=query.version_id,
        total_rows=len(snapshot.rows) if presliced_total is None else presliced_total,
        matching_rows=len(rows) if presliced_total is None else presliced_total,
        page=query.page,
        page_size=query.page_size,
        schema_columns=columns,
        columns=[columns[i] for i in projected],
        rows=[
            PageRow(id=row.id, cells=[display(row.values[i]) for i in projected])
            for row in rows[start : start + query.page_size]
        ],
    )
