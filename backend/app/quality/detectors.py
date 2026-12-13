import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from app.exploration.schemas import ExplorerColumn
from app.exploration.values import (
    NUMERICAL,
    TEMPORAL,
    binary64,
    boolean_value,
    date_value,
    exact_row,
    missing,
    missing_like,
    nonfinite,
)
from app.storage.snapshots import SnapshotRow
from app.value_parsing import LOCAL_DATE, ambiguous_date, date_formats

from .outliers import OutlierResult, detect_outliers

INNER_SPACES = re.compile(r"\s{2,}")
CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
IDENTIFIER_WORD = re.compile(
    r"(?:^|[^a-z])(id|identifier|index|key|zip|postal|sku|code)(?:$|[^a-z])",
    re.IGNORECASE,
)


@dataclass
class Candidate:
    subtype: str
    rows: list[SnapshotRow]
    opportunities: int
    counts: dict[str, int] = field(default_factory=dict)


@dataclass
class ColumnDetection:
    candidates: list[Candidate]
    outliers: list[OutlierResult]
    categorical_checked: int
    whitespace_failures: int
    native_checked: int
    native_failures: int
    finite_observations: int


def identifier_name(name: str) -> bool:
    return IDENTIFIER_WORD.search(CAMEL.sub(" ", name)) is not None


def duplicates(rows: tuple[SnapshotRow, ...]) -> list[SnapshotRow]:
    keys = [exact_row(row.values) for row in rows]
    counts = Counter(keys)
    return [row for row, key in zip(rows, keys, strict=True) if counts[key] > 1]


def detect_column(
    rows: tuple[SnapshotRow, ...], index: int, column: ExplorerColumn
) -> ColumnDetection:
    kind = column.logical_type
    categorical = kind == "categorical"
    numerical = kind in NUMERICAL
    hits: dict[str, list[SnapshotRow]] = defaultdict(list)
    placeholders: Counter[str] = Counter()
    variants: dict[str, set[str]] = defaultdict(set)
    numbers: list[tuple[SnapshotRow, float]] = []
    eligible, labels, native = 0, 0, 0

    for row in rows:
        value = row.values[index]
        if missing(value):
            hits["missing"].append(row)
            continue
        if column.missing_policy and column.missing_policy.matches(value):
            hits["policy_missing"].append(row)
            continue
        if missing_like(value):
            hits["missing_like"].append(row)
            key = (
                "empty_strings"
                if not value
                else "whitespace_only"
                if not value.strip()
                else "placeholder_tokens"
            )
            placeholders[key] += 1
            continue
        eligible += 1
        if isinstance(value, str):
            stripped = value.strip()
            if categorical:
                labels += 1
                normalized = INNER_SPACES.sub(" ", stripped).casefold()
                variants[normalized].add(value)
                if value != stripped or INNER_SPACES.search(stripped):
                    hits["categorical_whitespace"].append(row)
            elif value != stripped:
                hits["text_whitespace"].append(row)
            if LOCAL_DATE.fullmatch(stripped) and ambiguous_date(
                stripped, date_formats(stripped)
            ):
                hits["ambiguous_date"].append(row)
        if numerical:
            if type(value) in {int, float, Decimal}:
                native += 1
                if nonfinite(value):
                    hits["native_nonfinite"].append(row)
                    continue
            number = binary64(value)
            if number is None:
                hits["conversion_review"].append(row)
            else:
                numbers.append((row, number))
        elif (kind in TEMPORAL and date_value(value, kind) is None) or (
            kind == "boolean" and boolean_value(value) is None
        ):
            hits["conversion_review"].append(row)
        elif kind in {"mixed", "uncertain"}:
            hits["mixed_type"].append(row)

    collisions = {key for key, values in variants.items() if len(values) > 1}
    if collisions:
        hits["category_variants"] = [
            row
            for row in rows
            if isinstance(value := row.values[index], str)
            and not missing_like(value)
            and (
                column.missing_policy is None
                or not column.missing_policy.matches(value)
            )
            and INNER_SPACES.sub(" ", value.strip()).casefold() in collisions
        ]
    candidates = [
        Candidate(
            subtype,
            affected,
            len(rows)
            if subtype in {"missing", "missing_like", "policy_missing"}
            else labels
            if subtype in {"categorical_whitespace", "category_variants"}
            else native
            if subtype == "native_nonfinite"
            else eligible,
            dict(placeholders) if subtype == "missing_like" else {},
        )
        for subtype, affected in hits.items()
        if affected
    ]
    if kind == "datetime":
        formats: dict[str, list[SnapshotRow]] = defaultdict(list)
        for row in rows:
            value = row.values[index]
            if (
                isinstance(value, str)
                and (
                    column.missing_policy is None
                    or not column.missing_policy.matches(value)
                )
                and date_value(value, kind) is not None
            ):
                formats[value.strip()[10]].append(row)
        if len(formats) > 1:
            candidates.append(
                Candidate(
                    "datetime_format",
                    [row for items in formats.values() for row in items],
                    eligible,
                )
            )
    return ColumnDetection(
        candidates,
        [
            detect_outliers(column.id, numbers, len(rows), method)
            for method in ("iqr", "zscore")
        ]
        if numerical
        else [],
        labels,
        len(hits["categorical_whitespace"]),
        native,
        len(hits["native_nonfinite"]),
        len(numbers),
    )
