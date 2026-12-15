"""Descriptive ML diagnostics. No fitted model, split or data mutation."""

from collections import Counter
from itertools import combinations
from statistics import mean

import numpy as np

from app.analytics.advanced import flags
from app.analytics.drift import invalid, label, role
from app.analytics.relationships import numerical_arrays, pearson
from app.exploration.missingness import analytical_snapshot
from app.exploration.values import (
    NUMERICAL,
    TEMPORAL,
    binary64,
    date_value,
    exact_key,
    missing,
    nonfinite,
)


def vif(arrays, names):
    p = len(names)
    if p < 2:
        return {"reason": "Select at least two numeric features."}
    matrix = np.column_stack(arrays)
    matrix = matrix[np.isfinite(matrix).all(axis=1)]
    n = len(matrix)
    result = {"complete": n}
    if n <= p:
        return {
            **result,
            "reason": f"Need more than {p} complete rows for {p} features.",
        }
    if np.any(np.min(matrix, axis=0) == np.max(matrix, axis=0)):
        return {
            **result,
            "reason": "A numeric feature is constant on the complete rows.",
        }
    matrix /= np.max(np.abs(matrix), axis=0)
    matrix -= matrix.mean(axis=0)
    scale = np.linalg.norm(matrix, axis=0)
    if np.any(scale == 0):
        return {**result, "reason": "Variation below analytical precision."}
    matrix /= scale
    corr = matrix.T @ matrix
    try:
        if np.linalg.cond(corr) > 1e10:
            return {
                **result,
                "reason": "Singular or ill-conditioned feature correlations. Review redundant features.",
            }
        result["values"] = [
            {"feature": name, "vif": max(1.0, float(v))}
            for name, v in zip(names, np.diag(np.linalg.inv(corr)), strict=True)
        ]
    except np.linalg.LinAlgError:
        result["reason"] = "Unstable correlation matrix."
    return result


def readiness(snapshot, columns, spec):
    features = spec.features
    target = spec.target
    special = [i for i in (spec.identifier, spec.temporal, spec.group) if i is not None]
    if (
        len(set(features)) != len(features)
        or target in features + special
        or any(i < 0 or i >= len(columns) for i in [target, *features, *special])
    ):
        invalid("Choose a separate target and distinct valid features.")
    snap = analytical_snapshot(snapshot, columns)
    rows = [r.values for r in snap.rows]
    n = len(rows)
    if not n:
        invalid("The selected version has no rows.")
    findings = []

    def note(level, title, evidence, action):
        findings.append(
            {"priority": level, "title": title, "evidence": evidence, "action": action}
        )

    classification = spec.task == "classification"
    t = columns[target]

    def absent(v):
        return missing(v) or nonfinite(v)

    if not classification and t.logical_type not in NUMERICAL:
        invalid("Regression requires a numeric target. Review its type in Clean.")
    usable = [
        i
        for i, r in enumerate(rows)
        if not absent(r[target]) and (classification or binary64(r[target]) is not None)
    ]
    gaps = sum(missing(r[target]) for r in rows)
    if len(usable) < n:
        note(
            1,
            "Incomplete target",
            f"{gaps} missing and {n - len(usable) - gaps} incompatible of {n} rows.",
            "Verify labels before splitting. Do not impute outcomes by default.",
        )
    if not usable:
        invalid(f"No eligible target observations in {n} rows ({gaps} missing).")
    y = numerical_arrays(snap, [target])[0] if not classification else None
    median = None
    if not classification:
        finite = y[usable]
        # Average only the central values to preserve small medians and avoid overflow.
        lo, hi = (len(finite) - 1) // 2, len(finite) // 2
        middle = np.partition(finite, (lo, hi))
        median = mean((float(middle[lo]), float(middle[hi])))
    classes = Counter()
    names = {}
    groups = {}
    for i in usable:
        value = rows[i][target]
        k = (
            exact_key(value)
            if classification
            else ("At or below median" if y[i] <= median else "Above median")
        )
        groups[i] = k
        if k not in names:
            names[k] = label(value) if classification else k
        classes[k] += 1
    distribution = [{"label": names[k], "count": v} for k, v in classes.most_common(20)]
    if classification:
        if len(classes) == 1:
            note(
                1,
                "Single class",
                f"All {len(usable)} labels are identical.",
                "Review target selection and sample coverage.",
            )
        elif max(classes.values()) >= 3 * min(classes.values()):
            note(
                2,
                "Class imbalance",
                f"Largest class {max(classes.values())}, smallest {min(classes.values())} across {len(classes)} classes.",
                "Check per-class coverage and class-specific metrics.",
            )
        if len(classes) > 20 or t.logical_type in TEMPORAL | {"mixed", "uncertain"}:
            note(
                2,
                "Check classification target",
                f"{len(classes)} distinct labels among {len(usable)} usable rows, type {t.logical_type}.",
                "Verify that these are discrete outcomes.",
            )
    elif np.min(finite) == np.max(finite):
        note(
            1,
            "Constant target",
            f"No numerical variation in {len(usable)} labels.",
            "Check the outcome definition.",
        )

    signatures = Counter()
    observations = set()
    conflicts = set()
    seen = {}
    for i in usable:
        key = tuple(exact_key(rows[i][j]) for j in features)
        outcome = exact_key(rows[i][target])
        signatures[key] += 1
        observations.add((key, outcome))
        if seen.setdefault(key, outcome) != outcome:
            conflicts.add(key)
    duplicates = len(usable) - len(observations)
    repeated = len(usable) - len(signatures)
    if repeated:
        note(
            1 if conflicts else 2,
            "Repeated feature patterns",
            f"{duplicates} excess identical observations and {len(conflicts)} feature patterns with different labels across {len(usable)} usable rows.",
            "Investigate label provenance and keep related observations together. Different outcomes can be legitimate.",
        )

    splits = []
    if spec.identifier is not None:
        values = [
            rows[i][spec.identifier]
            for i in usable
            if not absent(rows[i][spec.identifier])
        ]
        unique = len({exact_key(v) for v in values})
        if unique < len(usable):
            note(
                2,
                "Check entity boundaries",
                f"{columns[spec.identifier].name} has {unique} distinct IDs, {len(values) - unique} repeat rows and {len(usable) - len(values)} gaps.",
                "Check repeated entities before using a random split. Consider holding out entire groups.",
            )
    for idx, kind in ((spec.temporal, "Chronological"), (spec.group, "Group-aware")):
        if idx is None:
            continue
        col = columns[idx]
        vals = [rows[i][idx] for i in usable if not absent(rows[i][idx])]
        if kind == "Chronological":
            vals = (
                [date_value(v, col.logical_type) for v in vals]
                if col.logical_type in TEMPORAL
                else []
            )
            vals = [v for v in vals if v is not None]
        count = len({exact_key(v) for v in vals})
        reason = f"{col.name} has {count} distinct eligible values, {len(usable) - len(vals)} excluded."
        if count < 2 or len(vals) != len(usable):
            note(
                1,
                kind + " split needs review",
                reason,
                "Resolve missing or incompatible values and ensure at least two distinct partitions.",
            )
        else:
            splits.append(
                reason
                + (
                    " Train on earlier observations and test on later ones. Keep tied timestamps together."
                    if kind == "Chronological"
                    else " Hold out entire groups to test generalization to new entities."
                )
            )
    if spec.temporal is not None and spec.group is not None:
        splits.append(
            "Check both entity overlap and time order. A single grouping rule may not protect against future information."
        )
    elif spec.temporal is None and spec.group is None:
        if len(usable) < 2 or (classification and len(classes) < 2):
            splits.append("Insufficient outcomes for a useful holdout.")
        elif classification:
            splits.append(
                "Use a stratified split to preserve class proportions if rows are independent and both partitions can cover every class."
                if min(classes.values()) >= 2
                else "Singleton classes prevent stratified coverage of both partitions. Review labels and collect more examples."
            )
        else:
            splits.append(
                "Use a random train/test split only for independent, exchangeable observations without time or group structure."
            )
    if repeated:
        splits.append(
            "Check repeated feature patterns before splitting. Avoid placing copies on both sides."
        )

    numeric = [j for j in features if columns[j].logical_type in NUMERICAL]
    arrays = numerical_arrays(snap, numeric)
    numbers = dict(zip(numeric, arrays, strict=True))
    summaries = []
    for j in features:
        col = columns[j]
        name = col.name
        typed = col.logical_type
        counts = Counter(exact_key(r[j]) for r in rows if not absent(r[j]))
        distinct = len(counts)
        present = sum(counts.values())
        mode = max(counts.values(), default=0)
        missing_count = sum(missing(r[j]) for r in rows)
        by_group = Counter(groups[i] for i in usable if missing(rows[i][j]))
        stats = {
            "name": name,
            "type": typed,
            "role": role(col),
            "missing": missing_count,
            "distinct": distinct,
            "mode": mode,
            "present": present,
            "by_group": [by_group[k] for k, _ in classes.most_common(20)],
        }
        summaries.append(stats)

        def feature(level, title, evidence, action, name=name):
            note(level, f"{name} · {title}", evidence, action)

        if missing_count:
            feature(
                2,
                "Missing values",
                f"{missing_count}/{n} missing. See breakdown by target group.",
                "Investigate the mechanism. Compare training-only imputation and missing indicators.",
            )
        if distinct <= 1:
            feature(
                1,
                "Constant or empty",
                f"{distinct} observed values across {present} eligible rows.",
                "Consider exclusion. Check whether missingness carries information.",
            )
        elif mode >= 0.95 * present:
            feature(
                2,
                "Near constant",
                f"Most common value occurs {mode}/{present} times (at least 95%).",
                "Investigate rare values before exclusion.",
            )
        if (
            j == spec.identifier
            or role(col) == "identifier"
            or (
                typed in {"text", "categorical"}
                and distinct == present
                and present >= 10
            )
        ):
            feature(
                1,
                "Possible identifier",
                f"{distinct} distinct in {present} present rows. Role {role(col)}.",
                "Exclude arbitrary IDs from predictors. Use entity keys for split checks.",
            )
        if j in (spec.temporal, spec.group):
            feature(
                2,
                "Partition column used as feature",
                f"Selected for splitting with {distinct} values.",
                "Verify availability at prediction time and avoid memorizing groups.",
            )
        if typed in {"text", "categorical", "boolean"}:
            high = distinct >= 20 and distinct >= 0.5 * present
            feature(
                2 if high else 3,
                "High cardinality" if high else "Encoding",
                f"{distinct} categories among {present} usable rows.",
                "Consider pooling rare levels before encoding."
                if high
                else "Use an encoder with an unknown-level policy for models requiring numeric inputs.",
            )
        elif j not in numbers:
            feature(
                2,
                "Review feature type",
                f"{typed} across {n} observations.",
                "Derive time components available at prediction time."
                if typed in TEMPORAL
                else "Verify values and explicitly convert or exclude this feature.",
            )
        if j in numbers:
            x = numbers[j]
            values = x[np.isfinite(x)]
            invalid_count = n - missing_count - len(values)
            if invalid_count:
                feature(
                    1,
                    "Incompatible numbers",
                    f"{invalid_count} nonmissing values outside analytical precision.",
                    "Validate parsing and magnitude before scaling.",
                )
            if len(values):
                stats.update(low=float(values.min()), high=float(values.max()))
                feature(
                    3,
                    "Scaling",
                    f"Range {values.min():.5g} to {values.max():.5g} on {len(values)} values.",
                    "Consider standardization for distance-based or penalized methods. Tree splits usually do not require it.",
                )
                outside = flags(values, "IQR")
                if outside is not None and outside.any():
                    feature(
                        2,
                        "Outlier sensitivity",
                        f"{int(outside.sum())}/{len(values)} outside 1.5 IQR fences.",
                        "Compare robust scaling. Verify unusual values without automatically deleting them.",
                    )
        agreement = sum(
            exact_key(rows[i][j]) == exact_key(rows[i][target]) for i in usable
        )
        if agreement == len(usable):
            feature(
                1,
                "Potential target leakage",
                f"Exact target match on {agreement}/{len(usable)} usable labels.",
                "Check lineage and when the value becomes known. Agreement alone does not establish leakage.",
            )
        elif not classification and j in numbers:
            corr = pearson(numbers[j], y)
            if corr.pairs >= 4 and abs(corr.coefficient or 0) >= 0.995:
                feature(
                    1,
                    "Possible target proxy",
                    f"Pearson r={corr.coefficient:.5g} on {corr.pairs} pairs.",
                    "Check for outcome-derived values. A strong relationship alone is inconclusive.",
                )
        elif classification and len(classes) > 1:
            mapping = {
                (exact_key(rows[i][j]), groups[i])
                for i in usable
                if not absent(rows[i][j])
            }
            levels = {k for k, _ in mapping}
            if (
                len(levels) == len(mapping)
                and 1 < len(levels) <= len(usable) / 2
                and all(not absent(rows[i][j]) for i in usable)
            ):
                feature(
                    1,
                    "Possible target proxy",
                    f"{len(levels)} levels each identify one class on {len(usable)} rows.",
                    "Investigate collection timing. Determinism in this sample does not prove leakage.",
                )
    correlations = []
    for a, b in combinations(numeric, 2):
        corr = pearson(numbers[a], numbers[b])
        if corr.pairs >= 3 and abs(corr.coefficient or 0) >= 0.9:
            correlations.append(
                {
                    "left": columns[a].name,
                    "right": columns[b].name,
                    "r": corr.coefficient,
                    "pairs": corr.pairs,
                }
            )
    if correlations:
        note(
            2,
            "Numerical redundancy",
            f"{len(correlations)} pairs have absolute Pearson correlation at least 0.90 on three or more rows.",
            "Check correlated features together before exclusion.",
        )
    factors = vif(arrays, [columns[j].name for j in numeric])
    if factors.get("reason") and len(numeric) > 1:
        note(
            2,
            "VIF unavailable",
            factors["reason"],
            "Review complete rows, constants and linear combinations.",
        )
    elif any(item["vif"] >= 5 for item in factors.get("values", [])):
        note(
            2,
            "Multicollinearity",
            f"Maximum VIF {max(item['vif'] for item in factors['values']):.4g} on {factors['complete']} complete rows.",
            "Investigate unstable linear coefficients. Five is a screening heuristic.",
        )
    return {
        "rows": n,
        "usable": len(usable),
        "target": t.name,
        "target_missing": gaps,
        "distribution": distribution,
        "group_count": len(classes),
        "median": median,
        "duplicate_excess": duplicates,
        "conflicting_patterns": len(conflicts),
        "features": summaries,
        "splits": splits,
        "correlations": correlations,
        "vif": factors,
        "findings": sorted(findings, key=lambda item: item["priority"]),
    }
