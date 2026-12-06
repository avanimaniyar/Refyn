import itertools
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from math import fsum

from app.exploration.profiling import finite
from app.exploration.values import aware, binary64, date_value, missing
from app.ingestion.validation import ImportErrorResponse
from app.storage.snapshots import Snapshot

from .schemas import MAX_PERIODS, Aggregation, Coverage, Interval, Period


def period_start(day: date, interval: Interval) -> date:
    match interval:
        case "weekly":
            return day - timedelta(days=day.weekday())
        case "monthly":
            return day.replace(day=1)
        case "yearly":
            return day.replace(month=1, day=1)
    return day


def period_index(day: date, interval: Interval) -> int:
    match interval:
        case "weekly":
            return day.toordinal() // 7
        case "monthly":
            return day.year * 12 + day.month
        case "yearly":
            return day.year
    return day.toordinal()


def aggregate(values: list[float], method: Aggregation):
    if not values:
        return None
    if method == "min":
        return min(values)
    if method == "max":
        return max(values)
    if method == "median":
        ordered = sorted(values)
        middle = len(ordered) // 2
        return (
            ordered[middle]
            if len(ordered) % 2
            else stable_sum([ordered[middle - 1], ordered[middle]], 2)
        )
    return stable_sum(values, len(values) if method == "mean" else 1)


def stable_sum(values: list[float], divisor: int) -> float | None:
    try:
        return finite(fsum(values) / divisor)
    except OverflowError:
        scale = max(map(abs, values)) or 1.0
        return finite((fsum(value / scale for value in values) / divisor) * scale)


def series(
    snapshot: Snapshot,
    date_index: int,
    kind: str,
    measure: int | None,
    interval: Interval,
    method: Aggregation,
):
    counts: dict[date, int] = defaultdict(int)
    observations: dict[date, list[float]] = defaultdict(list)
    awareness = set()
    date_missing = date_invalid = measure_missing = measure_invalid = 0
    for row in snapshot.rows:
        raw = row.values[date_index]
        if missing(raw):
            date_missing += 1
            continue
        value = date_value(raw, kind)
        if value is None:
            date_invalid += 1
            continue
        if isinstance(value, datetime):
            offset = aware(value)
            try:
                day = value.astimezone(UTC).date() if offset else value.date()
            except OverflowError:
                date_invalid += 1
                continue
            awareness.add(offset)
            if len(awareness) > 1:
                raise ImportErrorResponse(
                    422,
                    "MIXED_TIMEZONES",
                    "Use a date column with consistent timezone awareness.",
                )
        else:
            day = value
        period = period_start(day, interval)
        counts[period] += 1
        if len(counts) > MAX_PERIODS:
            raise ImportErrorResponse(
                422,
                "PERIOD_LIMIT",
                "Choose a wider grouping interval.",
                max_periods=MAX_PERIODS,
            )
        if measure is not None:
            raw_measure = row.values[measure]
            number = binary64(raw_measure)
            if number is not None:
                observations[period].append(number)
            elif missing(raw_measure):
                measure_missing += 1
            else:
                measure_invalid += 1
    periods = [
        Period(
            start=period.isoformat(),
            rows=count,
            valid=count if measure is None else len(observations[period]),
            value=count if measure is None else aggregate(observations[period], method),
        )
        for period, count in sorted(counts.items())
    ]
    for previous, following in itertools.pairwise(periods):
        following.gap_before = (
            period_index(date.fromisoformat(following.start), interval)
            - period_index(date.fromisoformat(previous.start), interval)
            > 1
        )
    total = len(snapshot.rows)
    valid_dates = total - date_missing - date_invalid
    dates = Coverage(
        total=total, valid=valid_dates, missing=date_missing, incompatible=date_invalid
    )
    measures = (
        Coverage(
            total=valid_dates,
            valid=valid_dates - measure_missing - measure_invalid,
            missing=measure_missing,
            incompatible=measure_invalid,
        )
        if measure is not None
        else None
    )
    timezone = (
        "Calendar dates"
        if kind == "date"
        else "UTC"
        if True in awareness
        else "Offset-free"
    )
    return periods, dates, measures, timezone
