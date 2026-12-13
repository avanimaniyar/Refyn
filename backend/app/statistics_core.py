"""Shared coverage and finite-result conventions."""

from math import isfinite


def percent(count: int, total: int) -> float | None:
    return 100 * count / total if total else None


def finite(value: float) -> float | None:
    return float(value) if isfinite(value) else None
