from collections import Counter
from dataclasses import dataclass
from heapq import nsmallest
from math import ceil, fsum, isfinite, sqrt

import numpy as np
import pandas as pd

from app.ingestion.schemas import Dataset
from app.statistics_core import finite, percent
from app.storage.snapshots import Snapshot

from .schemas import (
    Bin,
    ColumnProfile,
    ColumnSummary,
    DatasetProfile,
    DateStats,
    ExplorerColumn,
    Frequency,
    NumericStats,
    TextStats,
)
from .values import (
    NUMERICAL,
    TEMPORAL,
    aware,
    binary64,
    date_value,
    display,
    exact_key,
    exact_row,
    missing,
    missing_like,
    nonfinite,
    text_value,
)

TOP_VALUES = 10


@dataclass(frozen=True)
class Profile:
    summary: DatasetProfile
    columns: dict[str, ColumnProfile]


def numeric_profile(values: list[object]) -> NumericStats:
    return numeric_stats(
        [number for value in values if (number := binary64(value)) is not None],
        len(values),
    )


def numeric_stats(
    converted: list[float], total: int, *, include_histogram: bool = True
) -> NumericStats:
    size = len(converted)
    invalid = total - size
    if not size:
        return NumericStats(
            valid=0, invalid=invalid, note="No finite binary64 values available."
        )
    array = pd.Series(converted, dtype="float64").to_numpy(copy=False)
    smallest, largest = float(array.min()), float(array.max())
    scale = max(abs(smallest), abs(largest)) or 1.0
    scaled = array / scale
    q1, median, q3 = np.quantile(scaled, [0.25, 0.5, 0.75], method="linear")
    sample_sd = float(np.std(scaled, ddof=1)) * scale if size > 1 else None
    sample_variance = sample_sd * sample_sd if sample_sd is not None else None
    frequency = Counter(converted)
    max_frequency = max(frequency.values())
    total_modes = sum(count == max_frequency for count in frequency.values())
    modes = nsmallest(
        TOP_VALUES,
        (value for value, count in frequency.items() if count == max_frequency),
    )
    histogram = (
        numerical_bins(scaled, smallest, largest, scale) if include_histogram else []
    )
    try:
        mean = fsum(value / size for value in converted)
    except OverflowError:
        # A rounded partial sum can exceed binary64 even though the mathematical mean cannot.
        mean = float(np.mean(scaled)) * scale
    notes = []
    if size < 2:
        notes.append(
            "Sample variance and standard deviation require at least two values."
        )
    if invalid:
        notes.append(
            "Non-numerical, non-finite or binary64 out-of-range values were excluded."
        )
    span = finite(largest - smallest)
    iqr = finite(float(q3 - q1) * scale)
    if (
        span is None
        or iqr is None
        or (sample_variance is not None and not isfinite(sample_variance))
    ):
        notes.append("Statistics outside the finite binary64 range are unavailable.")
    return NumericStats(
        valid=size,
        invalid=invalid,
        mean=finite(mean),
        median=finite(float(median) * scale),
        modes=modes,
        mode_count=total_modes,
        mode_frequency=max_frequency,
        minimum=smallest,
        maximum=largest,
        range=span,
        sample_variance=finite(sample_variance)
        if sample_variance is not None
        else None,
        sample_standard_deviation=finite(sample_sd) if sample_sd is not None else None,
        q1=finite(float(q1) * scale),
        q3=finite(float(q3) * scale),
        iqr=iqr,
        histogram=histogram,
        note=" ".join(notes) or None,
    )


def numerical_bins(
    scaled,
    smallest: float,
    largest: float,
    scale: float,
    *,
    bins: int | None = None,
    original=None,
) -> list[Bin]:
    if smallest == largest or scaled.min() == scaled.max():
        label = (
            f"{smallest:.6g}"
            if smallest == largest
            else f"{smallest:.6g} to {largest:.6g}"
        )
        return [Bin(label=label, count=len(scaled), lower=smallest, upper=largest)]
    edges = np.unique(
        np.linspace(
            scaled.min(), scaled.max(), (bins or min(12, ceil(sqrt(len(scaled))))) + 1
        )
    )
    counts, _ = np.histogram(scaled, bins=edges)
    bounds = [float(edge) * scale for edge in edges]
    bounds[0], bounds[-1] = smallest, largest
    if original is not None:
        bounds = sorted(set(bounds))
        counts, _ = np.histogram(original, bins=bounds)
    return [
        Bin(
            label=f"{lower:.6g} to {upper:.6g}",
            count=int(count),
            lower=lower,
            upper=upper,
        )
        for count, lower, upper in zip(counts, bounds[:-1], bounds[1:], strict=True)
    ]


def temporal_profile(values: list[object], kind: str) -> DateStats:
    valid = [
        (parsed, text_value(value))
        for value in values
        if (parsed := date_value(value, kind)) is not None
    ]
    if not valid:
        return DateStats(
            valid=0,
            invalid=len(values),
            note="No valid ISO dates or timestamps available.",
        )
    invalid = len(values) - len(valid)
    if len({aware(parsed) for parsed, _ in valid}) > 1:
        return DateStats(
            valid=len(valid),
            invalid=invalid,
            note="Offset-aware and offset-free timestamps cannot share a chronological range.",
        )
    try:
        first = min(valid, key=lambda pair: pair[0])
        last = max(valid, key=lambda pair: pair[0])
        local_start = min(parsed.toordinal() for parsed, _ in valid)
        local_end = max(parsed.toordinal() for parsed, _ in valid)
    except OverflowError:
        return DateStats(
            valid=len(valid),
            invalid=invalid,
            note="Chronological range is unavailable.",
        )
    unit = (
        4
        if local_end - local_start > 366
        else 7
        if local_end - local_start > 14
        else 10
    )
    buckets = sorted(Counter(parsed.isoformat()[:unit] for parsed, _ in valid).items())
    stride = ceil(len(buckets) / 12)
    distribution = []
    for index in range(0, len(buckets), stride):
        group = buckets[index : index + stride]
        label = group[0][0] if len(group) == 1 else f"{group[0][0]} to {group[-1][0]}"
        distribution.append(Bin(label=label, count=sum(count for _, count in group)))
    return DateStats(
        valid=len(valid),
        invalid=invalid,
        earliest=first[1],
        latest=last[1],
        distribution=distribution,
    )


def column_profile(
    dataset: Dataset, column: ExplorerColumn, values: list[object]
) -> ColumnProfile:
    physical = sum(map(missing, values))
    policy = column.missing_policy
    present = [
        value
        for value in values
        if not missing(value) and (policy is None or not policy.matches(value))
    ]
    counts: dict[object, tuple[object, int]] = {}
    for value in present:
        key = exact_key(value)
        counts[key] = (value, counts.get(key, (None, 0))[1] + 1)
    top = nsmallest(
        TOP_VALUES,
        counts.values(),
        key=lambda item: (
            -item[1],
            type(item[0]).__name__,
            text_value(item[0]),
        ),
    )
    frequencies = [
        Frequency(
            value=display(value, 96), count=count, percent=100 * count / len(present)
        )
        for value, count in top
    ]
    lengths = [len(value) for value in present if isinstance(value, str)]
    summary = ColumnSummary(
        **column.model_dump(),
        non_missing=len(present),
        missing=len(values) - len(present),
        physical_missing=physical,
        policy_missing=len(values) - len(present) - physical,
        missing_percent=percent(len(values) - len(present), len(values)),
        distinct=len(counts),
        uniqueness_percent=percent(len(counts), len(present)),
        completeness_percent=percent(len(present), len(values)),
        missing_like_text=sum(map(missing_like, present)),
        non_finite=sum(map(nonfinite, present)),
    )
    del counts
    detail = ColumnProfile(
        dataset_id=dataset.id,
        version_id=dataset.active_version.id,
        column=summary,
        top_values=frequencies,
        remaining_distinct=summary.distinct - len(top),
        remaining_count=len(present) - sum(count for _, count in top),
        text=TextStats(
            count=len(lengths),
            minimum_length=min(lengths),
            maximum_length=max(lengths),
            mean_length=sum(lengths) / len(lengths),
        )
        if lengths and column.logical_type not in NUMERICAL | TEMPORAL
        else None,
        numeric=numeric_profile(present) if column.logical_type in NUMERICAL else None,
        temporal=temporal_profile(present, column.logical_type)
        if column.logical_type in TEMPORAL
        else None,
    )

    evidence = column.type_evidence
    identifier = evidence and evidence.role == "identifier"
    num = detail.numeric
    temporal = detail.temporal
    detail.column.readiness = {
        "Numerical": "Identifier"
        if identifier
        else "Check type"
        if not num or not num.valid
        else f"{num.valid} finite",
        "Correlation": "Check identifier"
        if identifier
        else "Check pairs"
        if num and num.valid >= 2 and num.minimum != num.maximum
        else "Needs variation",
        "Grouping": "No values"
        if not summary.distinct
        else "High cardinality"
        if summary.distinct > 50 or identifier
        else f"{summary.distinct} groups",
        "Time series": f"{temporal.valid} dates"
        if temporal and temporal.valid
        else "Needs dates",
        "Modelling": "Exclude identifier?"
        if identifier
        else "Check gaps"
        if summary.missing
        else "Review type"
        if column.logical_type in {"mixed", "uncertain"} or num and num.invalid
        else "Check leakage",
    }
    return detail


def build_profile(
    dataset: Dataset,
    snapshot: Snapshot,
    columns: list[ExplorerColumn],
    snapshot_bytes: int,
) -> Profile:
    counts = Counter(exact_row(row.values) for row in snapshot.rows)
    duplicate_excess = len(snapshot.rows) - len(counts)
    group_rows = sum(count for count in counts.values() if count > 1)
    group_count = sum(count > 1 for count in counts.values())
    del counts
    details = {
        column.id: column_profile(
            dataset, column, [row.values[index] for row in snapshot.rows]
        )
        for index, column in enumerate(columns)
    }
    missing_cells = sum(detail.column.missing for detail in details.values())
    total_cells = len(snapshot.rows) * len(columns)
    summary = DatasetProfile(
        dataset_id=dataset.id,
        filename=dataset.filename,
        source_bytes=dataset.size_bytes,
        snapshot_bytes=snapshot_bytes,
        version=dataset.active_version,
        rows=len(snapshot.rows),
        columns=len(columns),
        total_cells=total_cells,
        missing_cells=missing_cells,
        non_missing_cells=total_cells - missing_cells,
        physical_missing_cells=sum(
            detail.column.physical_missing for detail in details.values()
        ),
        policy_missing_cells=sum(
            detail.column.policy_missing for detail in details.values()
        ),
        missing_percent=percent(missing_cells, total_cells),
        duplicate_excess=duplicate_excess,
        duplicate_group_rows=group_rows,
        duplicate_groups=group_count,
        type_distribution=dict(Counter(column.logical_type for column in columns)),
        column_summaries=[detail.column for detail in details.values()],
    )
    return Profile(summary=summary, columns=details)
