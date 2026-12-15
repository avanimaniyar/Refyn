"""Read-only comparisons on typed snapshot values."""

import math
from collections import Counter
from heapq import nlargest

import numpy as np

from app.exploration.profiling import numeric_stats
from app.exploration.values import (
    NUMERICAL,
    binary64,
    display,
    exact_key,
    missing,
    nonfinite,
)
from app.ingestion.validation import ImportErrorResponse


def invalid(message):
    raise ImportErrorResponse(422, "ASSESSMENT_CONFIG", message)


def role(column):
    return column.type_evidence.role if column.type_evidence else "unknown"


def label(value):
    cell = display(value, 72)
    return f"{cell.kind} {cell.text or ''}" + ("..." if cell.truncated else "")


def distance(a, b):
    """Empirical CDF maximum and integral on the union of observed points."""
    x, y = np.sort(a), np.sort(b)
    points = np.union1d(x, y)
    delta = np.abs(
        np.searchsorted(x, points, side="right") * len(y)
        - np.searchsorted(y, points, side="right") * len(x)
    )
    gap = delta.astype(float) / (len(x) * len(y))

    # Split the sole interval crossing zero to avoid overflowing its length.
    def areas():
        for i in range(len(points) - 1):
            lo, hi = float(points[i]), float(points[i + 1])
            if lo < 0 < hi:
                yield -lo * float(gap[i])
                yield hi * float(gap[i])
            else:
                yield (hi - lo) * float(gap[i])

    try:
        w = math.fsum(areas())
    except OverflowError:
        w = None
    return float(max(gap)), w


def histogram(a, b):
    lo = min(min(a), min(b))
    hi = max(max(a), max(b))
    if hi == lo:
        return [{"lo": lo, "hi": hi, "left": len(a), "right": len(b)}]
    # Interpolate without subtracting opposite extremes.
    edges = sorted({lo, hi, *[lo * (1 - i / 10) + hi * (i / 10) for i in range(1, 10)]})
    edges = [v for v in edges if lo <= v <= hi]

    def counts(values):
        return np.bincount(
            np.searchsorted(edges[1:-1], values, side="right"), minlength=len(edges) - 1
        )

    return [
        {"lo": edges[i], "hi": edges[i + 1], "left": int(x), "right": int(y)}
        for i, (x, y) in enumerate(zip(counts(a), counts(b), strict=True))
    ]


def divergence(a, b):
    n, m = sum(a.values()), sum(b.values())

    def term(k):
        p, q = a[k] / n, b[k] / m
        mid = (p + q) / 2
        return (
            (p * math.log2(p / mid) if p else 0) + (q * math.log2(q / mid) if q else 0)
        ) / 2

    return max(0.0, min(1.0, math.fsum(term(k) for k in a.keys() | b.keys())))


def sample(snap, col, i, kind):
    values = []
    physical = policy = 0
    for row in snap.rows:
        v = row.values[i]
        if missing(v):
            physical += 1
        elif col.missing_policy and col.missing_policy.matches(v):
            policy += 1
        elif kind == "number":
            number = binary64(v)
            if number is not None:
                values.append(number)
        elif not nonfinite(v):
            values.append(v)
    info = {
        "name": col.name,
        "type": col.logical_type,
        "role": role(col),
        "physical": physical,
        "policy": policy,
        "used": len(values),
        "excluded": len(snap.rows) - len(values),
    }
    if kind == "number":
        stats = numeric_stats(values, len(values), include_histogram=False)
        info.update(
            stats.model_dump(
                include={
                    "minimum",
                    "maximum",
                    "mean",
                    "median",
                    "sample_standard_deviation",
                    "note",
                }
            )
        )
    else:
        info["distinct"] = len({exact_key(v) for v in values})
    return info, values


def compare_column(left, right, i, j):
    lc, rc = left[1][i], right[1][j]
    kinds = ["number" if c.logical_type in NUMERICAL else "category" for c in (lc, rc)]
    l, a = sample(left[0], lc, i, kinds[0])
    r, b = sample(right[0], rc, j, kinds[1])
    result = {"left": l, "right": r}
    if kinds[0] != kinds[1] or (
        kinds[0] == "category"
        and (
            lc.logical_type in {"mixed", "uncertain"}
            or rc.logical_type in {"mixed", "uncertain"}
            or (
                lc.logical_type != rc.logical_type
                and not {lc.logical_type, rc.logical_type} <= {"text", "categorical"}
            )
        )
    ):
        result["reason"] = "Incompatible or uncertain types. Review the mapping."
    elif kinds[0] == "number" and (not a or not b):
        result["reason"] = "Each side needs at least one eligible observation."
    elif kinds[0] == "number":
        ks, w = distance(a, b)
        result.update(ks=ks, wasserstein=w, bins=histogram(a, b))
        if w is None:
            result["reason"] = "Wasserstein distance exceeds finite binary64 range."
    else:
        if not a or not b:
            result["reason"] = "Both sides need eligible categories for divergence."
        x, y = Counter(map(exact_key, a)), Counter(map(exact_key, b))
        names = {exact_key(v): v for v in a + b}
        added = [k for k in y if k not in x]
        removed = [k for k in x if k not in y]
        top = nlargest(20, names, key=lambda k: x[k] + y[k])
        result.update(
            js=divergence(x, y) if a and b else None,
            new_count=len(added),
            removed_count=len(removed),
            new=[label(names[k]) for k in added[:20]],
            removed=[label(names[k]) for k in removed[:20]],
            frequencies=[
                {"category": label(names[k]), "left": x[k], "right": y[k]} for k in top
            ],
        )
    return result


def align(left, right, pairs, keys):
    indices = [pairs[k] for k in keys]

    def index(source, side):
        snap, cols = source
        by_key = {}
        types = [set() for _ in indices]
        for row in snap.rows:
            key = []
            for n, pair in enumerate(indices):
                i = pair[side]
                value = row.values[i]
                policy = cols[i].missing_policy
                if (
                    missing(value)
                    or nonfinite(value)
                    or (policy and policy.matches(value))
                ):
                    invalid(
                        "Missing alignment keys. Choose complete keys or turn off alignment."
                    )
                types[n].add(type(value))
                key.append(exact_key(value))
            key = tuple(key)
            if key in by_key:
                invalid(
                    "Duplicate alignment keys. Choose unique keys or turn off alignment."
                )
            by_key[key] = row.values
        return by_key, types

    a, x = index(left, 0)
    b, y = index(right, 1)
    for n, (i, j) in enumerate(indices):
        t = {left[1][i].logical_type, right[1][j].logical_type}
        if (
            (len(t) > 1 and not (t <= NUMERICAL or t <= {"text", "categorical"}))
            or (a and b and x[n] != y[n])
            or len(x[n] | y[n]) > 1
        ):
            invalid(
                "Incompatible key types. Use the same stored and compatible logical types."
            )
    common = a.keys() & b.keys()
    changed = sum(
        any(exact_key(a[k][i]) != exact_key(b[k][j]) for i, j in pairs) for k in common
    )
    return {
        "added": len(b) - len(common),
        "removed": len(a) - len(common),
        "modified": changed,
        "unchanged": len(common) - changed,
    }


def compare(left, right, pairs, keys):
    if (
        any(len(pair) != 2 for pair in pairs)
        or len(set(keys)) != len(keys)
        or any(k < 0 or k >= len(pairs) for k in keys)
    ):
        invalid("Select valid mapped keys.")
    result = {}
    for side, (snap, cols) in enumerate((left, right)):
        mapped = {p[side] for p in pairs}
        if len(mapped) != len(pairs) or any(i < 0 or i >= len(cols) for i in mapped):
            invalid("Map each column at most once on each side.")
        result["added" if side else "removed"] = [
            c.name for i, c in enumerate(cols) if i not in mapped
        ]
        result["right" if side else "left"] = {
            "rows": len(snap.rows),
            "columns": len(cols),
        }
    if keys:
        result["alignment"] = align(left, right, pairs, keys)
    result["columns"] = [compare_column(left, right, i, j) for i, j in pairs]
    return result
