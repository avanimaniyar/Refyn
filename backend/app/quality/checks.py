"""Read-only portable validation and bounded category suggestions."""

import operator
import unicodedata
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import Field

from app.exploration.values import date_value, display, exact_key, number_value
from app.ingestion.inference import logical_value
from app.transformations.cleaning.common import Strict, invalid
from app.transformations.patterns import BoundedPattern
from app.transformations.preparation import gap


def fingerprint(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(
        sorted("".join(c if c.isalnum() else " " for c in normalized).split())
    )


def similarity(a, b):
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(row[-1] + 1, prev[j] + 1, prev[j - 1] + (x != y)))
        prev = row
    return 1 - prev[-1] / max(len(a), len(b))


def clusters(snapshot, columns, i, threshold):
    counts = Counter(
        v
        for row in snapshot.rows
        if isinstance(v := row.values[i], str) and not gap(v, columns[i])
    )
    labels = [v for v in counts if 0 < len(v) <= 64 and v.strip()]
    labels = sorted(labels, key=lambda v: (-counts[v], v))[:150]
    used = set()
    results = []
    keys = {s: fingerprint(s) for s in labels}
    budget = 2_000_000
    compared = 0
    for pos, a in enumerate(labels):
        if a in used or not keys[a]:
            continue
        for b in labels[pos + 1 :]:
            if b in used or not keys[b]:
                continue
            x, y = keys[a], keys[b]
            if min(len(x), len(y)) < threshold * max(len(x), len(y)):
                continue
            if x != y:
                cost = len(x) * len(y)
                if cost > budget:
                    continue
                budget -= cost
            compared += 1
            score = similarity(x, y)
            if score >= threshold:
                used.add(b)
                results.append(
                    {
                        "source": b,
                        "count": counts[b],
                        "canonical": a,
                        "frequency": counts[a],
                        "similarity": score,
                    }
                )
                if len(results) == 100:
                    break
        if len(results) == 100:
            break
    return {
        "suggestions": results,
        "distinct": len(counts),
        "considered": len(labels),
        "compared": compared,
    }


class Rule(Strict):
    schema_version: Literal[1] = 1
    column: str = Field(min_length=1, max_length=128)
    kind: Literal[
        "required",
        "range",
        "allowed",
        "unique",
        "type",
        "length",
        "pattern",
        "date",
        "compare",
    ]
    low: str = Field(default="", max_length=128)
    high: str = Field(default="", max_length=128)
    allowed: list[str] = Field(default_factory=list, max_length=100)
    expected: Literal["integer", "decimal", "boolean", "text", "date", "datetime"] = (
        "text"
    )
    pattern: str = Field(default="", max_length=96)
    other: str = Field(default="", max_length=128)
    comparison: Literal["lt", "le", "gt", "ge", "eq", "ne"] = "le"


def validate_rule(rule, snapshot, columns, page):
    names = [c.name for c in columns]
    if (
        rule.column not in names
        or rule.kind == "compare"
        and (rule.other not in names or rule.column == rule.other)
    ):
        raise invalid("Choose existing distinct column names.")
    i = names.index(rule.column)
    kind = rule.kind
    pattern = BoundedPattern(rule.pattern) if kind == "pattern" else None
    if kind == "allowed" and (
        not rule.allowed or any(len(v) > 256 for v in rule.allowed)
    ):
        raise invalid("Supply 1 to 100 allowed text labels of at most 256 characters.")
    if kind in {"range", "length", "date"}:
        parse = {"range": Decimal, "length": int, "date": date.fromisoformat}[kind]
        try:
            low = parse(rule.low) if rule.low else None
            high = parse(rule.high) if rule.high else None
            if (
                low is None
                and high is None
                or any(
                    isinstance(v, Decimal) and not v.is_finite() for v in (low, high)
                )
                or low is not None
                and high is not None
                and low > high
            ):
                raise ValueError
        except (InvalidOperation, ValueError) as exc:
            raise invalid(
                "Enter ordered inclusive bounds in the expected format."
            ) from exc
    if kind == "compare":
        j = names.index(rule.other)
    if kind == "unique":
        counts = Counter(
            exact_key(r.values[i])
            for r in snapshot.rows
            if not gap(r.values[i], columns[i])
        )

    def passes(value, row):
        if kind == "required":
            return not gap(value, columns[i])
        if kind == "unique":
            return counts[exact_key(value)] == 1
        if kind == "allowed":
            return isinstance(value, str) and value in rule.allowed
        if kind == "pattern":
            return isinstance(value, str) and pattern.matches(value) is not None
        if kind == "type":
            return (
                logical_value(value) == rule.expected
                or rule.expected == "decimal"
                and logical_value(value) == "integer"
            )
        if kind == "compare":
            x, y = number_value(value), number_value(row.values[j])
            return (
                x is not None
                and y is not None
                and getattr(operator, rule.comparison)(x, y)
            )
        if kind == "length":
            if not isinstance(value, str):
                return False
            v = len(value)
        elif kind == "date":
            v = date_value(value, "date")
        else:
            v = number_value(value)
        return (
            v is not None and (low is None or low <= v) and (high is None or v <= high)
        )

    failures = skipped = 0
    evidence = []
    for pos, row in enumerate(snapshot.rows, 1):
        value = row.values[i]
        if kind != "required" and (
            gap(value, columns[i])
            or kind == "compare"
            and gap(row.values[j], columns[j])
        ):
            skipped += 1
        elif not passes(value, row):
            if (page - 1) * 25 <= failures < page * 25:
                evidence.append(
                    {
                        "position": pos,
                        "row_id": row.id,
                        "value": display(value),
                        "other": display(row.values[j]) if kind == "compare" else None,
                    }
                )
            failures += 1
    return {
        "rule": rule,
        "violations": failures,
        "skipped": skipped,
        "checked": len(snapshot.rows) - skipped,
        "evidence": evidence,
        "page": page,
    }
