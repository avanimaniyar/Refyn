from random import Random

import numpy as np

from app.exploration.values import binary64, display, exact_key, missing
from app.statistics_core import percent
from app.storage.snapshots import Snapshot

from .distributions import category_counts, category_order
from .schemas import MAX_GROUPS, Category, Correlation, Coverage, Point

SCATTER_SEED = 11


def numerical_arrays(snapshot: Snapshot, indexes: list[int]) -> list[np.ndarray]:
    return [
        np.fromiter(
            (binary64(row.values[index]) for row in snapshot.rows),
            dtype=np.float64,
            count=len(snapshot.rows),
        )
        for index in indexes
    ]


def pearson(x: np.ndarray, y: np.ndarray) -> Correlation:
    mask = np.isfinite(x) & np.isfinite(y)
    pairs = int(mask.sum())
    if pairs < 2:
        return Correlation(
            pairs=pairs,
            coefficient=None,
            reason="Requires at least two complete pairs.",
        )
    left, right = x[mask], y[mask]
    if left.min() == left.max() or right.min() == right.max():
        return Correlation(
            pairs=pairs,
            coefficient=None,
            reason="A variable is constant within this pair.",
        )

    # Scale before centering to prevent overflow, then scale centered arrays
    # again to keep the norms stable for tightly clustered observations.
    def unit(values):
        low, high = float(values.min()), float(values.max())
        span = high - low
        shifted = (
            (values - low) / span
            if np.isfinite(span)
            else values / np.max(np.abs(values))
        )
        centered = shifted - np.mean(shifted)
        amplitude = np.max(np.abs(centered))
        if not amplitude:
            return None
        centered = centered / amplitude
        return centered / np.linalg.norm(centered)

    a, b = unit(left), unit(right)
    if a is None or b is None:
        return Correlation(
            pairs=pairs,
            coefficient=None,
            reason="Variation is below analytical precision.",
        )
    value = float(np.clip(np.dot(a, b), -1, 1))
    if np.array_equal(a, b):
        value = 1.0
    elif np.array_equal(a, -b):
        value = -1.0
    return Correlation(pairs=pairs, coefficient=value)


def matrix(arrays: list[np.ndarray]) -> list[list[Correlation]]:
    lower = [[pearson(x, y) for y in arrays[: i + 1]] for i, x in enumerate(arrays)]
    return [
        [lower[max(i, j)][min(i, j)] for j in range(len(arrays))]
        for i in range(len(arrays))
    ]


def scatter(snapshot: Snapshot, x: int, y: int, group: int | None, limit: int):
    complete = []
    missing_pairs = incompatible_pairs = 0
    for index, row in enumerate(snapshot.rows):
        left, right = row.values[x], row.values[y]
        a, b = binary64(left), binary64(right)
        if a is not None and b is not None:
            complete.append((index, a, b))
        elif missing(left) or missing(right):
            missing_pairs += 1
        else:
            incompatible_pairs += 1
    total = len(complete)
    group_ids = {}
    groups = []
    other_id = missing_id = None
    if group is not None:
        counts, representatives, absent = category_counts(
            snapshot.rows[index].values[group] for index, _, _ in complete
        )
        chosen = sorted(
            counts, key=lambda key: (-counts[key], category_order(representatives[key]))
        )[:MAX_GROUPS]
        group_ids = {key: i for i, key in enumerate(chosen)}
        groups = [
            Category(
                kind="value",
                value=display(representatives[key], 96),
                count=counts[key],
                percent=percent(counts[key], total),
            )
            for key in chosen
        ]
        other = counts.total() - sum(counts[key] for key in chosen)
        if other:
            other_id = len(groups)
            groups.append(
                Category(kind="other", count=other, percent=percent(other, total))
            )
        if absent:
            missing_id = len(groups)
            groups.append(
                Category(kind="missing", count=absent, percent=percent(absent, total))
            )
    sample = (
        sorted(Random(SCATTER_SEED).sample(range(total), limit))
        if total > limit
        else range(total)
    )
    points = []
    for index in sample:
        position, a, b = complete[index]
        group_id = None
        if group is not None:
            value = snapshot.rows[position].values[group]
            group_id = (
                missing_id
                if missing(value)
                else group_ids.get(exact_key(value), other_id)
            )
        points.append(Point(x=a, y=b, position=position + 1, group=group_id))
    return (
        points,
        groups,
        total > limit,
        Coverage(
            total=len(snapshot.rows),
            valid=total,
            missing=missing_pairs,
            incompatible=incompatible_pairs,
        ),
    )
