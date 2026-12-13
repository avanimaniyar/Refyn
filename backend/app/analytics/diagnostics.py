from collections import Counter
from itertools import combinations
from math import sqrt

import numpy as np

from app.exploration.missingness import analytical_snapshot
from app.exploration.profiling import build_profile
from app.exploration.values import display, exact_key, missing
from app.quality.assessment import assess
from app.statistics_core import finite

from .advanced import robust
from .relationships import numerical_arrays, pearson


def missingness(snapshot, columns, index, measure):
    n = len(snapshot.rows)
    counts = np.zeros(n, dtype=np.int32)
    patterns = np.zeros(n, dtype=np.uint16)
    # Always include the selected column, then the first eleven others.
    subset = [index] + [j for j in range(len(columns)) if j != index][:11]
    masks = []
    rates = []
    for j, column in enumerate(columns):
        policy = column.missing_policy
        physical = np.fromiter(
            (missing(row.values[j]) for row in snapshot.rows), bool, count=n
        )
        mask = physical.copy()
        if policy:
            mask |= np.fromiter(
                (policy.matches(row.values[j]) for row in snapshot.rows), bool, count=n
            )
        counts += mask
        rates.append(
            {
                "column": column.name,
                "physical": int(physical.sum()),
                "policy": int(mask.sum() - physical.sum()),
                "missing %": 100 * int(mask.sum()) / n if n else None,
            }
        )
        if j in subset:
            masks.append((j, mask))
            patterns |= mask.astype(np.uint16) << subset.index(j)
    by_index = dict(masks)
    matrix = [
        {
            "left": columns[i].name,
            "right": columns[j].name,
            "both": int((by_index[i] & by_index[j]).sum()),
        }
        for i, j in combinations(subset, 2)
    ]
    groups = []
    difference = None
    if measure is not None:
        x = numerical_arrays(analytical_snapshot(snapshot, columns), [measure])[0]
        flag = by_index[index]
        for label, mask in (("Missing", flag), ("Observed", ~flag)):
            groups.append({"group": label, "rows": int(mask.sum()), **robust(x[mask])})
        a, b = groups
        if all(g.get("sample SD") is not None for g in groups):
            scale = max(abs(g[k]) for g in groups for k in ["sample SD", "mean"]) or 1
            sd = sqrt(sum((g["sample SD"] / scale) ** 2 for g in groups) / 2)
            if sd:
                difference = finite((a["mean"] / scale - b["mean"] / scale) / sd)
    return {
        "rates": rates,
        "matrix": matrix,
        "names": [columns[j].name for j in subset],
        "patterns": [
            {
                "missing columns": ", ".join(
                    columns[j].name for k, j in enumerate(subset) if p & (1 << k)
                )
                or "None",
                "rows": count,
            }
            for p, count in Counter(patterns.tolist()).most_common(10)
        ],
        "rows": [
            {"missing cells": k, "rows": v}
            for k, v in sorted(Counter(counts.tolist()).items())
        ],
        "groups": groups,
        "difference": difference,
    }


def impact(dataset, base, columns, draft):
    snapshots = [base, draft.execution.snapshot]
    schemas = [columns, draft.execution.columns]
    if not draft.has_changes:
        return []
    if any(
        len(s.rows) * max(1, len(s.columns)) > 50000 or len(s.columns) > 80
        for s in snapshots
    ):
        return [
            {
                "metric": "Detailed impact limited to 50,000 cells and 80 columns",
                "before": None,
                "after": None,
            }
        ]
    result = []

    def add(label, a, b):
        result.append({"metric": label, "before": a, "after": b})

    profiles = []
    quality = []
    masked = []
    for snap, cols in zip(snapshots, schemas, strict=True):
        profile = build_profile(dataset, snap, cols, 0)
        profiles.append(profile.columns)
        quality.append(assess(profile.summary, snap, cols).assessment)
        masked.append(analytical_snapshot(snap, cols))
    for field in ["missing_cells", "policy_missing_cells", "duplicate_excess", "score"]:
        add(field.replace("_", " ").title(), *(getattr(q, field) for q in quality))
    add("Quality findings", *(len(q.issues) for q in quality))
    affected = []
    for q in quality:
        hits = Counter()
        for finding in q.issues:
            hits[finding.subtype] += finding.affected
        affected.append(hits)
    for subtype in sorted(set(affected[0]) | set(affected[1])):
        if affected[0][subtype] != affected[1][subtype]:
            add(
                "Finding hits / " + subtype.replace("_", " "),
                affected[0][subtype],
                affected[1][subtype],
            )
    positions = [{c.id: i for i, c in enumerate(cols)} for cols in schemas]
    targets = {t.column_id for t in draft.execution.targets}
    for key in [k for k in positions[1] if k not in positions[0]][:3]:
        detail = profiles[1][key]
        add(detail.column.name + " / Missing", None, detail.column.missing)
        if detail.numeric:
            for field in ("valid", "mean", "median", "sample_standard_deviation"):
                add(
                    detail.column.name + " / " + field.replace("_", " "),
                    None,
                    getattr(detail.numeric, field),
                )
    common = sorted(
        (key for key in positions[0] if key in positions[1]),
        key=lambda key: key not in targets,
    )
    numerical = [key for key in common if all(p[key].numeric for p in profiles)]
    for key in common[:3]:
        left, right = (p[key] for p in profiles)
        name = left.column.name
        add(name + " / Rows", *(len(s.rows) for s in snapshots))
        add(name + " / Missing", left.column.missing, right.column.missing)
        if left.numeric or right.numeric:
            for field in [
                "valid",
                "mean",
                "median",
                "sample_standard_deviation",
                "sample_variance",
                "q1",
                "q3",
            ]:
                add(
                    name + " / " + field.replace("_", " "),
                    *(getattr(p.numeric, field, None) for p in (left, right)),
                )
            if key in numerical:
                arrays = [
                    numerical_arrays(s, [pos[key]])[0]
                    for s, pos in zip(masked, positions, strict=True)
                ]
                arrays = [a[np.isfinite(a)] for a in arrays]
                if all(len(a) for a in arrays):
                    scale = max(float(abs(a).max()) for a in arrays) or 1
                    scaled = [a / scale for a in arrays]
                    edges = np.linspace(
                        min(a.min() for a in scaled), max(a.max() for a in scaled), 6
                    )
                    if np.all(np.diff(edges) > 0):
                        hist = [np.histogram(a, edges)[0] for a in scaled]
                        for i in range(5):
                            add(
                                f"{name} / {edges[i] * scale:.6g} to {edges[i + 1] * scale:.6g} (count)",
                                *(int(h[i]) for h in hist),
                            )
        else:
            counts = []
            labels = {}
            for snap, pos in zip(masked, positions, strict=True):
                freq = Counter()
                for row in snap.rows:
                    v = row.values[pos[key]]
                    if not missing(v):
                        k = exact_key(v)
                        freq[k] += 1
                        labels[k] = display(v).text
                counts.append(freq)
            for rank, (k, _) in enumerate((counts[0] + counts[1]).most_common(5), 1):
                add(f"{name} / {labels[k]} (count)", *(c[k] for c in counts))
                result[-1]["ledger_metric"] = (
                    f"{name} / combined category rank {rank} (count)"
                )
    for x, y in combinations(numerical[:3], 2):
        add(
            f"Pearson / {profiles[0][x].column.name} and {profiles[0][y].column.name}",
            *(
                pearson(*numerical_arrays(s, [pos[x], pos[y]])).coefficient
                for s, pos in zip(masked, positions, strict=True)
            ),
        )
    return result
