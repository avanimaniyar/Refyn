from dataclasses import dataclass

import numpy as np

from app.exploration.profiling import finite, percent
from app.storage.snapshots import SnapshotRow

from .schemas import Method, Outlier


@dataclass(frozen=True)
class OutlierResult:
    metric: Outlier
    rows: list[SnapshotRow]


def detect_outliers(
    column_id: str, pairs: list[tuple[SnapshotRow, float]], total: int, method: Method
) -> OutlierResult:
    count = len(pairs)
    threshold, minimum = (1.5, 4) if method == "iqr" else (3.0, 11)
    common = {
        "column_id": column_id,
        "method": method,
        "threshold": threshold,
        "observations": count,
        "excluded": total - count,
    }
    if count < minimum:
        return OutlierResult(
            Outlier(
                **common,
                applicable=False,
                flagged=None,
                percent=None,
                lower=None,
                upper=None,
                reason=f"Requires at least {minimum} finite numerical observations.",
            ),
            [],
        )
    original = np.fromiter((value for _, value in pairs), dtype=np.float64, count=count)
    scale = float(np.max(np.abs(original))) or 1.0
    values = original / scale
    if method == "iqr":
        first, third = np.quantile(values, [0.25, 0.75], method="linear")
        spread = float(third - first)
        lower, upper = (
            float(first) - threshold * spread,
            float(third) + threshold * spread,
        )
        flags = (values < lower) | (values > upper)
        zero_reason = "The interquartile range is zero."
    else:
        center = float(np.mean(values))
        spread = float(np.std(values, ddof=0))
        lower, upper = center - threshold * spread, center + threshold * spread
        flags = np.abs((values - center) / spread) > threshold if spread else None
        zero_reason = "Population standard deviation is zero."
    if not spread:
        return OutlierResult(
            Outlier(
                **common,
                applicable=False,
                flagged=None,
                percent=None,
                lower=None,
                upper=None,
                reason=zero_reason,
            ),
            [],
        )
    flagged = [row for (row, _), flag in zip(pairs, flags, strict=True) if flag]
    return OutlierResult(
        Outlier(
            **common,
            applicable=True,
            flagged=len(flagged),
            percent=percent(len(flagged), count),
            lower=finite(lower * scale),
            upper=finite(upper * scale),
        ),
        flagged,
    )
