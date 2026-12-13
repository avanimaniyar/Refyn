from collections import Counter
from itertools import islice

import numpy as np

from app.exploration.profiling import numeric_stats, numerical_bins
from app.exploration.schemas import NumericStats
from app.exploration.values import binary64, display, exact_key, missing, text_value
from app.quality.outliers import detect_outliers
from app.statistics_core import percent
from app.storage.snapshots import Snapshot

from .schemas import (
    MAX_OUTLIER_EXAMPLES,
    Box,
    Category,
    CategoryOrder,
    Coverage,
    Observation,
)


def distribution(
    snapshot: Snapshot,
    index: int,
    column_id: str,
    bins: int,
    cached: NumericStats | None = None,
):
    present = [
        (position, row)
        for position, row in enumerate(snapshot.rows, 1)
        if not missing(row.values[index])
    ]
    pairs = [
        (position, row, number)
        for position, row in present
        if (number := binary64(row.values[index])) is not None
    ]
    values = np.array([number for _, _, number in pairs], dtype=np.float64)
    total, valid = len(snapshot.rows), len(values)
    coverage = Coverage(
        total=total,
        valid=valid,
        missing=total - len(present),
        incompatible=len(present) - valid,
    )
    stats = cached or numeric_stats(
        values.tolist(), len(present), include_histogram=False
    )
    outliers = detect_outliers(
        column_id, [(row, n) for _, row, n in pairs], total, "iqr"
    )
    metric = outliers.metric
    flags = {row.id for row in outliers.rows}
    examples = [
        Observation(position=position, value=n, stored=display(row.values[index]))
        for position, row, n in islice(
            ((pos, row, n) for pos, row, n in pairs if row.id in flags),
            MAX_OUTLIER_EXAMPLES,
        )
    ]
    whiskers = (
        [n for _, row, n in pairs if row.id not in flags] if metric.applicable else []
    )
    if valid and stats.minimum == stats.maximum and valid >= 4:
        whiskers = [stats.minimum]
    if valid:
        low, high = float(values.min()), float(values.max())
        scale = max(abs(low), abs(high)) or 1.0
        histogram = numerical_bins(
            values / scale, low, high, scale, bins=bins, original=values
        )
    else:
        histogram = []
    return (
        coverage,
        histogram,
        Box(
            q1=stats.q1,
            median=stats.median,
            q3=stats.q3,
            iqr=stats.iqr,
            lower_fence=metric.lower,
            upper_fence=metric.upper,
            lower_whisker=min(whiskers, default=None),
            upper_whisker=max(whiskers, default=None),
            flagged=metric.flagged,
            examples=examples,
            reason=metric.reason,
        ),
    )


def category_counts(values):
    counts: Counter = Counter()
    representatives = {}
    missing_count = 0
    for value in values:
        if missing(value):
            missing_count += 1
            continue
        key = exact_key(value)
        counts[key] += 1
        representatives.setdefault(key, value)
    return counts, representatives, missing_count


def category_order(value: object):
    text = text_value(value)
    return (text.casefold(), text, type(value).__name__)


def categories(values, top: int, order: CategoryOrder, include_missing: bool):
    counts, representatives, missing_count = category_counts(values)
    present = counts.total()
    denominator = present + (missing_count if include_missing else 0)
    ranked = sorted(
        counts, key=lambda key: (-counts[key], category_order(representatives[key]))
    )
    chosen = ranked[:top]
    if order != "frequency":
        chosen.sort(
            key=lambda key: category_order(representatives[key]),
            reverse=order == "desc",
        )
    result = [
        Category(
            kind="value",
            value=display(representatives[key], 96),
            count=counts[key],
            percent=percent(counts[key], denominator),
        )
        for key in chosen
    ]
    if len(counts) > top:
        other = present - sum(counts[key] for key in chosen)
        result.append(
            Category(kind="other", count=other, percent=percent(other, denominator))
        )
    if include_missing and missing_count:
        result.append(
            Category(
                kind="missing",
                count=missing_count,
                percent=percent(missing_count, denominator),
            )
        )
    return result, len(counts), missing_count, denominator, max(0, len(counts) - top)
