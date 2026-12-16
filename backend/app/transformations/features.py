"""Closed feature grammar. Fitting never accepts unchecked learned state."""

import operator
import unicodedata
from collections import Counter
from dataclasses import replace
from decimal import Decimal, DecimalException, Inexact, localcontext
from typing import Literal

from pydantic import Field

from app.exploration.schemas import Identity
from app.exploration.values import date_value, number_value, text_value

from .cleaning.common import indexes, invalid, register, scoped
from .patterns import BoundedPattern
from .preparation import Preparation, extend, gap
from .registry import column_position


class Feature(Preparation):
    _reused: bool = False
    name: str = Field(min_length=1, max_length=128)
    method: Literal[
        "add",
        "subtract",
        "multiply",
        "divide",
        "percentage",
        "condition",
        "year",
        "month",
        "day",
        "weekday",
        "length",
        "log",
        "sqrt",
        "equal_width",
        "quantile",
        "standard",
        "minmax",
        "robust",
        "one_hot",
        "ordinal",
        "frequency",
        "regex_replace",
        "regex_extract",
        "remove_prefix",
        "remove_suffix",
        "split",
        "combine",
        "substring",
        "whitespace",
        "unicode",
    ]
    failures: Literal["reject", "null"] = "reject"
    other: Identity | None = None
    constant: str | None = Field(default=None, max_length=128)
    comparison: Literal["lt", "le", "eq", "ne", "gt", "ge"] = "gt"
    yes: str = Field(default="Yes", max_length=256)
    no: str = Field(default="No", max_length=256)
    pattern: str = Field(default="", max_length=96)
    replacement: str = Field(default="", max_length=256)
    delimiter: str = Field(default="", max_length=128)
    additional: list[Identity] = Field(default_factory=list, max_length=7)
    start: int = Field(default=0, ge=0, le=65536)
    length: int = Field(default=1, ge=1, le=65536)
    parts: int = Field(default=2, ge=2, le=16)
    bins: int = Field(default=4, ge=2, le=50)
    normalization: Literal["NFC", "NFKC", "NFD", "NFKD"] = "NFC"
    order: list[str] = Field(default_factory=list, max_length=100)
    allow_rounding: bool = False
    fitted: dict[str, str | list[str]] | None = None


ARITH = {
    "add": operator.add,
    "subtract": operator.sub,
    "multiply": operator.mul,
    "divide": operator.truediv,
    "percentage": operator.truediv,
}
SCALE = {"standard", "minmax", "robust", "equal_width", "quantile"}
ENCODE = {"ordinal", "frequency", "one_hot"}
TEXT = {
    "regex_replace",
    "regex_extract",
    "remove_prefix",
    "remove_suffix",
    "split",
    "combine",
    "substring",
    "whitespace",
    "unicode",
}


def number(v):
    n = number_value(v)
    if (
        n is None
        or not n.is_finite()
        or abs(n.adjusted()) > 300
        or abs(n.as_tuple().exponent) > 512
        or len(n.as_tuple().digits) > 512
    ):
        raise ValueError
    return n


def quantile(ordered, fraction):
    pos = fraction * (len(ordered) - 1)
    k = int(pos)
    return ordered[k] + (ordered[min(k + 1, len(ordered) - 1)] - ordered[k]) * (pos - k)


def fit(p, base, columns):
    i = column_position(columns, p.column_id)
    m = p.method
    state = {}
    if m in ENCODE:
        counts = Counter()
        for row in base.rows:
            v = row.values[i]
            if gap(v, columns[i]):
                continue
            if not isinstance(v, str) or len(v) > 128:
                raise invalid(
                    "Encoding requires stored text labels of at most 128 characters."
                )
            counts[v] += 1
            if len(counts) > (16 if m == "one_hot" else 100):
                raise invalid(
                    "At most 16 one-hot labels or 100 ordinal/frequency labels are supported."
                )
        if not counts:
            raise invalid("No present categories to fit.")
        labels = sorted(counts)
        if m == "ordinal":
            if set(p.order) != set(labels) or len(p.order) != len(labels):
                raise invalid(
                    "List every observed category exactly once, lowest first."
                )
            labels = p.order
        state = {
            "labels": labels,
            "counts": [str(counts[label]) for label in labels],
            "total": str(sum(counts.values())),
        }
    if m in SCALE and not p.allow_rounding:
        raise invalid("Confirm 34-digit decimal precision for numerical features.")
    if m in SCALE:
        data = []
        for row in base.rows:
            v = row.values[i]
            if not gap(v, columns[i]):
                try:
                    data.append(number(v))
                except ValueError:
                    if p.failures == "reject":
                        raise invalid("Fitting requires numerical observations.")
        if not data:
            raise invalid("No valid measurements to fit.")
        data.sort()
        n = len(data)
        with localcontext() as ctx:
            ctx.prec = 1100
            low, high = data[0], data[-1]
            if m in ("equal_width", "quantile"):
                edges = [
                    low + (high - low) * k / p.bins
                    if m == "equal_width"
                    else quantile(data, Decimal(k) / p.bins)
                    for k in range(1, p.bins)
                ]
                if (
                    low == high
                    or len(set(edges)) != len(edges)
                    or low in edges
                    or high in edges
                ):
                    raise invalid(
                        "Repeated bin edges. Reduce the bin count or change methods."
                    )
                state = {"edges": [str(x) for x in edges]}
            else:
                if m == "standard":
                    center = sum(data) / n
                    spread = (sum((v - center) ** 2 for v in data) / n).sqrt()
                elif m == "robust":
                    center = quantile(data, Decimal(".5"))
                    spread = quantile(data, Decimal(".75")) - quantile(
                        data, Decimal(".25")
                    )
                else:
                    center, spread = low, high - low
                if not spread:
                    raise invalid("Scaling requires a positive spread.")
                state = {"center": str(center), "spread": str(spread)}
            state["valid"] = str(n)
    if p.fitted is not None and p.fitted != state:
        raise invalid("Fitted parameters do not match this version.")
    return p.model_copy(update={"fitted": state})


def derive(p, base, columns):
    m = p.method
    i = column_position(columns, p.column_id)
    names = [p.name]
    kind = "decimal"
    state = p.fitted or {}
    labels = state.get("labels", [])
    mapping = {label: k for k, label in enumerate(labels)}
    j = column_position(columns, p.other) if p.other else None
    extra = indexes(columns, p.additional)
    rhs = None
    if m in ARITH or m == "condition":
        if (j is None) == (p.constant is None):
            raise invalid("Choose one operand column or numerical constant.")
        if j is None:
            try:
                rhs = number(p.constant)
            except ValueError as exc:
                raise invalid("Enter a finite numerical constant.") from exc
    if m == "combine" and (not extra or i in extra):
        raise invalid("Choose at least one additional distinct column.")
    if m in {"remove_prefix", "remove_suffix", "split"} and not p.delimiter:
        raise invalid("Provide a nonempty delimiter or affix.")
    regex = BoundedPattern(p.pattern) if m.startswith("regex") else None
    if m in TEXT or m == "condition":
        kind = "text"
    if m in {
        "length",
        "year",
        "month",
        "day",
        "weekday",
        "equal_width",
        "quantile",
        "ordinal",
        "one_hot",
    }:
        kind = "integer"
    if m in {"split", "one_hot"}:
        names = [
            f"{p.name}_{k + 1}" for k in range(p.parts if m == "split" else len(labels))
        ]
    if len(names) * len(base.rows) > 200000:
        raise invalid("A feature preview may generate at most 200,000 cells.")
    if m in {"frequency", "log", "sqrt"} and not p.allow_rounding:
        raise invalid("Confirm 34-digit decimal precision for numerical features.")
    failures = gaps = rounded = 0
    warnings = [
        "Source columns stay intact. Missing inputs including policy exclusions produce null."
    ]
    if m in SCALE | ENCODE:
        warnings.append(
            "Reusing recorded fitted values. Verify their provenance and leakage risk."
            if p._reused
            else "Fit uses this entire version. Split training data first to avoid leakage."
        )
    if p.allow_rounding:
        warnings.append(
            "Numerical features use 34 significant digits, round half even."
        )
    result = {"Generated columns": len(names)}
    if labels:
        result["Category order"] = labels
        result["Category counts"] = state["counts"]
    if m in SCALE:
        result["Fit observations"] = int(state["valid"])
    if "edges" in state:
        result["Inclusive upper edges"] = state["edges"]
    edges = [Decimal(x) for x in state.get("edges", [])]

    def calculate(v, row):
        if m in ENCODE:
            if v not in mapping:
                raise invalid(
                    "Unseen category. Refit or standardize labels before encoding."
                )
            k = mapping[v]
            if m == "one_hot":
                return tuple(int(index == k) for index in range(len(labels)))
            if m == "ordinal":
                return (k,)
            return (Decimal(state["counts"][k]) / Decimal(state["total"]),)
        if m in {"year", "month", "day", "weekday"}:
            day = date_value(v, "date") or date_value(v, "datetime")
            if not day:
                raise ValueError
            return (day.isoweekday() if m == "weekday" else getattr(day, m),)
        if m == "combine":
            return (p.delimiter.join(text_value(row.values[k]) for k in [i, *extra]),)
        if m in TEXT | {"length"}:
            if not isinstance(v, str):
                raise ValueError
            match m:
                case "regex_replace":
                    return (regex.replace(v, p.replacement),)
                case "regex_extract":
                    match = regex.matches(v)
                    if not match:
                        raise ValueError
                    return (match.group(),)
                case "length":
                    return (len(v),)
                case "remove_prefix":
                    return (v.removeprefix(p.delimiter),)
                case "remove_suffix":
                    return (v.removesuffix(p.delimiter),)
                case "split":
                    pieces = v.split(p.delimiter, p.parts - 1)
                    return (*pieces, *([None] * (p.parts - len(pieces))))
                case "substring":
                    return (v[p.start : p.start + p.length],)
                case "whitespace":
                    return (" ".join(v.split()),)
                case "unicode":
                    return (unicodedata.normalize(p.normalization, v),)
        x = number(v)
        if m in ARITH or m == "condition":
            y = number(row.values[j]) if j is not None else rhs
            if m == "condition":
                return (p.yes if getattr(operator, p.comparison)(x, y) else p.no,)
            value = ARITH[m](x, y)
            return (value * 100 if m == "percentage" else value,)
        if edges:
            return (1 + sum(x > edge for edge in edges),)
        if m in SCALE:
            return ((x - Decimal(state["center"])) / Decimal(state["spread"]),)
        if m == "log" and x <= 0 or m == "sqrt" and x < 0:
            raise ValueError
        return (x.ln() if m == "log" else x.sqrt(),)

    def generate():
        nonlocal failures, gaps, rounded
        inputs = [i] + (
            extra
            if m == "combine"
            else [j]
            if j is not None and (m in ARITH or m == "condition")
            else []
        )
        with localcontext() as ctx:
            ctx.prec = 34 if p.allow_rounding else 1100
            for row in base.rows:
                if any(gap(row.values[k], columns[k]) for k in inputs):
                    gaps += 1
                    yield (None,) * len(names)
                    continue
                try:
                    ctx.clear_flags()
                    values = calculate(row.values[i], row)
                    if ctx.flags[Inexact]:
                        if not p.allow_rounding:
                            raise invalid(
                                "This result requires rounding. Confirm 34 digits or change the operation."
                            )
                        rounded += 1
                    if any(
                        isinstance(value, Decimal)
                        and (not value.is_finite() or abs(value.adjusted()) > 307)
                        for value in values
                    ):
                        raise ValueError
                except (
                    ValueError,
                    DecimalException,
                    ZeroDivisionError,
                    OverflowError,
                ) as exc:
                    failures += 1
                    if p.failures == "reject":
                        raise invalid(
                            "Incompatible value, missing match, zero divisor, invalid domain or overflow. Review inputs or explicitly allow null results."
                        ) from exc
                    values = (None,) * len(names)
                yield values

    built = extend(
        p, base, columns, names, [kind] * len(names), generate(), result, warnings
    )
    result.update(
        {
            "Failed rows set to null": failures,
            "Missing input rows": gaps,
            "Rounded results": rounded,
        }
    )
    return built


_operation = register(
    "derive_column",
    "Create feature",
    "transform",
    "Generate typed columns without overwriting the inputs.",
    Feature,
    scoped,
    derive,
    effects=("columns",),
)
FEATURE = replace(
    _operation, fit=fit, info=_operation.info.model_copy(update={"group": "Features"})
)


def reuse_fit(p: Feature) -> None:
    """Validate imported state without learning from the scoring dataset."""
    p._reused = True
    m = p.method
    state = p.fitted or {}
    if m not in SCALE | ENCODE:
        if state:
            raise invalid("Unexpected fit for this method.")
        return

    def numeric(key):
        if not isinstance(key, str) or len(key) > 1200:
            raise ValueError
        value = Decimal(key)
        if not value.is_finite() or abs(value.adjusted()) > 1100:
            raise ValueError
        return value

    try:
        if m in ENCODE:
            labels, counts = state["labels"], state["counts"]
            if (
                not isinstance(labels, list)
                or not isinstance(counts, list)
                or not 1 <= len(labels) <= (16 if m == "one_hot" else 100)
                or len(set(labels)) != len(labels)
                or len(counts) != len(labels)
                or any(len(v) > 128 for v in labels)
                or any(not c.isdecimal() or len(c) > 9 or int(c) < 1 for c in counts)
                or str(sum(map(int, counts))) != state["total"]
                or (m == "ordinal" and labels != p.order)
            ):
                raise ValueError
        else:
            if (
                not p.allow_rounding
                or not isinstance(state["valid"], str)
                or not state["valid"].isdecimal()
                or not 0 < int(state["valid"]) <= 100000
            ):
                raise ValueError
            if m in {"equal_width", "quantile"}:
                if not isinstance(state["edges"], list):
                    raise ValueError
                edges = [numeric(v) for v in state["edges"]]
                if len(edges) != p.bins - 1 or edges != sorted(set(edges)):
                    raise ValueError
            else:
                numeric(state["center"])
                if numeric(state["spread"]) <= 0 or "edges" in state:
                    raise ValueError
        allowed = (
            {"labels", "counts", "total"}
            if m in ENCODE
            else {"valid", "edges"}
            if m in {"equal_width", "quantile"}
            else {"valid", "center", "spread"}
        )
        if set(state) != allowed:
            raise ValueError
    except (KeyError, ValueError, TypeError, DecimalException) as exc:
        raise invalid(
            "Invalid or missing fitted parameters. Review the method or refit."
        ) from exc
