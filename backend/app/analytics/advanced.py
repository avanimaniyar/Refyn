"""Bounded float64 summaries and complete-pair comparisons."""

from collections import Counter
from math import atanh, frexp, fsum, ldexp, sqrt, tanh

import numpy as np
import pandas as pd

from app.exploration.values import binary64, exact_key, missing
from app.statistics_core import finite

from .relationships import pearson

KENDALL_LIMIT = 20000


def kendall(x, y):
    # Sweep sorted x groups. Query earlier groups before inserting tied x.
    order = np.lexsort((y, x))
    a = x[order]
    b = np.unique(y[order], return_inverse=True)[1].tolist()
    n = len(a)
    tree = [0] * (n + 1)

    def prefix(k):
        total = 0
        while k:
            total += tree[k]
            k -= k & -k
        return total

    score = ties = i = 0
    while i < n:
        j = i + 1
        while j < n and a[j] == a[i]:
            j += 1
        ties += (j - i) * (j - i - 1) // 2
        for rank in b[i:j]:
            score += prefix(rank) + prefix(rank + 1) - i
        for rank in b[i:j]:
            k = rank + 1
            while k <= n:
                tree[k] += 1
                k += k & -k
        i = j
    pairs = n * (n - 1) // 2
    denom = sqrt(
        (pairs - ties) * (pairs - sum(t * (t - 1) // 2 for t in Counter(b).values()))
    )
    return score / denom if denom else None


def pair(x, y, method="pearson"):
    ok = np.isfinite(x) & np.isfinite(y)
    a, b = x[ok], y[ok]
    n = len(a)
    result = pearson(a, b)
    result.excluded = len(x) - n
    if method == "covariance" and n >= 2:
        sa, sb = float(np.max(abs(a))) or 1.0, float(np.max(abs(b))) or 1.0
        u, v = a / sa, b / sb
        scaled = float(np.dot(u - u.mean(), v - v.mean())) / (n - 1)
        # Combine exponents separately to avoid intermediate overflow for
        # opposing scales, e.g. 1e308 paired with 1e-307.
        ma, ea = frexp(sa)
        mb, eb = frexp(sb)
        mc, ec = frexp(scaled)
        try:
            value = ldexp(ma * mb * mc, ea + eb + ec)
        except OverflowError:
            value = float("inf")
        result.coefficient = finite(value) if value or not scaled else None
        result.reason = (
            None if result.coefficient is not None else "Outside float64 range."
        )
    elif result.coefficient is not None:
        if method == "spearman":
            result.coefficient = pearson(
                pd.Series(a).rank().to_numpy(), pd.Series(b).rank().to_numpy()
            ).coefficient
        elif method == "kendall":
            if n > KENDALL_LIMIT:
                result.coefficient = None
                result.reason = "Kendall is limited to 20,000 complete pairs."
            else:
                result.coefficient = kendall(a, b)
        elif n >= 4 and abs(result.coefficient) < 1 - 1e-15:
            z = atanh(result.coefficient)
            width = 1.959963984540054 / sqrt(n - 3)
            result.interval = (tanh(z - width), tanh(z + width))
    return result


def robust(values):
    x = values[np.isfinite(values)]
    n = len(x)
    if not n:
        return {"valid": 0}
    scale = float(max(abs(x))) or 1.0
    s = np.sort(x / scale)
    q1, m, q3 = np.quantile(s, [0.25, 0.5, 0.75])
    k = n // 10
    centered = s - s.mean()
    amp = max(abs(centered))
    skew = kurt = None
    if amp:
        z = centered / amp
        z /= np.sqrt(np.mean(z * z))
        if n >= 3:
            skew = float(np.mean(z**3)) * sqrt(n * (n - 1)) / (n - 2)
        if n >= 4:
            kurt = (
                (n - 1)
                * ((n + 1) * (float(np.mean(z**4)) - 3) + 6)
                / ((n - 2) * (n - 3))
            )

    def units(v):
        return finite(float(v) * scale)

    return {
        "valid": n,
        "mean": units(s.mean()),
        "median": units(m),
        "MAD": units(np.median(abs(s - m))),
        "IQR": units(q3 - q1),
        "trimmed mean": units(s[k : n - k].mean()),
        "winsorized mean": units(np.clip(s, s[k], s[n - k - 1]).mean()),
        "skewness": skew,
        "excess kurtosis": kurt,
        "sample SD": units(np.std(s, ddof=1)) if n > 1 else None,
    }


def flags(x, method):
    if len(x) < {"IQR": 4, "Z": 11, "Modified Z": 3}[method]:
        return None
    s = x / (float(max(abs(x))) or 1)
    q1, m, q3 = np.quantile(s, [0.25, 0.5, 0.75])
    if method == "IQR":
        d = 1.5 * (q3 - q1)
        return (s < q1 - d) | (s > q3 + d) if d else None
    if method == "Z":
        sd = s.std()
        return abs(s - s.mean()) > 3 * sd if sd else None
    mad = np.median(abs(s - m))
    return 0.6744897501960817 * abs(s - m) > 3.5 * mad if mad else None


def sensitivity(x, y, gaps):
    ok = np.isfinite(x) & np.isfinite(y)
    a, b = x[ok], y[ok]
    scenarios = []

    def add(label, u, v, count):
        scenarios.append(
            {
                "scenario": label,
                "changed": count,
                "pairs": len(u),
                **{
                    method: pair(u, v, method).coefficient
                    for method in ("pearson", "spearman", "kendall")
                },
            }
        )

    add("Observed", a, b, 0)
    for method in ("IQR", "Z", "Modified Z"):
        left, right = flags(a, method), flags(b, method)
        if left is None or right is None:
            scenarios.append({"scenario": method + " unavailable", "changed": None})
            continue
        keep = ~(left | right)
        add("Exclude " + method, a[keep], b[keep], int(sum(~keep)))
    observed = robust(y)
    distributions = [{"scenario": "Observed", **observed}]
    bins = []
    finite_y = y[np.isfinite(y)]
    if len(finite_y):
        scale = float(np.max(abs(finite_y))) or 1.0
        edges = np.linspace(
            float(finite_y.min()) / scale, float(finite_y.max()) / scale, 9
        )
        if np.all(np.diff(edges) > 0):
            bins = [
                {
                    "Y interval": f"{low * scale:.7g} to {high * scale:.7g}",
                    "observed": int(count),
                }
                for low, high, count in zip(
                    edges[:-1],
                    edges[1:],
                    np.histogram(finite_y / scale, edges)[0],
                    strict=True,
                )
            ]
    for key in ("mean", "median"):
        if observed.get(key) is not None:
            simulated = np.where(gaps, observed[key], y)
            if bins:
                counts = np.histogram(simulated[np.isfinite(simulated)] / scale, edges)[
                    0
                ]
                for bucket, count in zip(bins, counts, strict=True):
                    bucket[key + " fill"] = int(count)
            mask = np.isfinite(simulated) & np.isfinite(x)
            add("Fill Y with " + key, x[mask], simulated[mask], int(gaps.sum()))
            distributions.append(
                {"scenario": key.title() + " fill", **robust(simulated)}
            )
    return {
        "scenarios": scenarios,
        "bins": bins,
        "distributions": distributions,
        "excluded": len(x) - len(a),
    }


def association(rows, i, j, eta):
    groups = Counter()
    levels = Counter()
    cells = Counter()
    values = []
    for row in rows:
        x, y = row.values[i], row.values[j]
        if missing(x) or missing(y):
            continue
        key = exact_key(x)
        if eta:
            v = binary64(y)
            if v is None:
                continue
            values.append((key, v))
        else:
            label = exact_key(y)
            levels[label] += 1
            cells[key, label] += 1
        groups[key] += 1
    n = sum(groups.values())
    r, c = len(groups), len(levels)
    value = None
    if 1 < r < n and eta:
        scale = max(abs(v) for _, v in values) or 1
        mean = fsum(v / scale for _, v in values) / n
        total = fsum((v / scale - mean) ** 2 for _, v in values)
        sums = Counter()
        for key, v in values:
            sums[key] += v / scale - mean
        if total and min(v for _, v in values) != max(v for _, v in values):
            value = min(1.0, fsum(sums[k] ** 2 / t for k, t in groups.items()) / total)
    elif 1 < r < n and 1 < c < n:
        phi = fsum(t * t / (groups[a] * levels[b]) for (a, b), t in cells.items()) - 1
        corrected = max(0, phi - (r - 1) * (c - 1) / (n - 1))
        value = sqrt(
            min(
                1.0,
                corrected
                / min((r - 1) * (n - r) / (n - 1), (c - 1) * (n - c) / (n - 1)),
            )
        )
    return {"value": value, "pairs": n, "excluded": len(rows) - n, "groups": r}
