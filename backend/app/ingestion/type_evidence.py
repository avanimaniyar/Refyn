from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from math import isfinite

import numpy as np

from app.value_parsing import (
    CURRENCIES,
    LEADING_ZERO,
    LOCAL_DATE,
    NumericLocale,
    ambiguous_date,
    date_formats,
    parse_boolean,
    parse_datetime_text,
    parse_number_text,
)

from .parsers import MISSING_FIELD
from .schemas import LogicalType, TypeEvidence

LOCALES: tuple[NumericLocale, ...] = ("en_US", "de_DE", "fr_FR")
ROLES = {
    "integer": "measurement",
    "decimal": "measurement",
    "categorical": "category",
    "boolean": "category",
    "date": "date",
    "datetime": "date",
}


def evidence(
    values: Iterable[object], baseline: LogicalType, identifier: bool
) -> TypeEvidence:
    kinds: Counter[str] = Counter()
    outcomes: Counter[tuple[str, bool]] = Counter()
    representatives: dict[tuple[str, bool], list[tuple[int, str]]] = {}
    formats: set[str] = set()
    locales: set[str] = set()
    currencies: set[str] = set()
    missing = 0
    for index, value in enumerate(values):
        if value is None or value is MISSING_FIELD:
            missing += 1
            continue
        kind, ambiguous = "text", False
        if identifier and isinstance(value, str):
            pass
        elif isinstance(value, (bool, np.bool_)):
            kind = "boolean"
        elif isinstance(value, (int, np.integer)):
            kind = "integer"
        elif isinstance(value, (float, np.floating, Decimal)):
            kind = (
                "decimal"
                if (
                    value.is_finite() if isinstance(value, Decimal) else isfinite(value)
                )
                else "invalid"
            )
        elif isinstance(value, datetime):
            kind = "datetime"
        elif isinstance(value, date):
            kind = "date"
        elif isinstance(value, str):
            text = value.strip()
            if not text:
                kind = "invalid"
            elif LEADING_ZERO.fullmatch(text):
                kind = "identifier"
            elif (number := parse_number_text(text)) is not None:
                if "." in text:
                    grouped = parse_number_text(text, "de_DE")
                    if grouped is not None and grouped != number:
                        ambiguous = True
                        locales.update(("en_US", "de_DE"))
                kind = (
                    "integer"
                    if number.as_tuple().exponent == 0
                    and "." not in text
                    and "e" not in text.lower()
                    else "decimal"
                )
            elif parse_boolean(text, extended=True) is not None:
                kind = "boolean"
                ambiguous = parse_boolean(text) is None
            elif len(text) >= 16 and text[10] in "T ":
                try:
                    parse_datetime_text(text)
                except ValueError:
                    pass
                else:
                    kind = "datetime"
            elif LOCAL_DATE.fullmatch(text) or (len(text) >= 8 and text[4] == "-"):
                options = date_formats(text)
                if options:
                    kind = "date"
                    formats.update(options)
                    ambiguous = ambiguous_date(text, options)
            if (
                kind == "text"
                and any(c.isdecimal() for c in text)
                and any(c in text for c in ",.%() " + CURRENCIES + "\u00a0\u202f")
            ):
                symbols = set(text) & set(CURRENCIES)
                currency = next(iter(symbols)) if len(symbols) == 1 else None
                candidates = {
                    locale: result
                    for locale in LOCALES
                    if (
                        result := parse_number_text(
                            text,
                            locale,
                            currency=currency,
                            percent="points",
                            accounting=True,
                        )
                    )
                    is not None
                }
                if candidates:
                    locales.update(candidates)
                    currencies.update(symbols)
                    kind = "decimal"
                    ambiguous = True  # Locale, currency units or percent interpretation require review.
        kinds[kind] += 1
        outcome = (kind, ambiguous)
        outcomes[outcome] += 1
        if isinstance(value, str):
            examples = representatives.setdefault(outcome, [])
            token = value[:96]
            if len(examples) < 5 and all(token != example for _, example in examples):
                examples.append((index, token))

    present = sum(kinds.values())

    if identifier:
        dominant = "text"
    else:
        candidates = {
            k: kinds[k] for k in ("integer", "decimal", "boolean", "date", "datetime")
        }
        candidates["decimal"] += candidates["integer"]
        if not kinds["decimal"]:
            candidates["decimal"] = 0
        candidate = max(candidates, key=candidates.__getitem__)
        # A majority suggests a type, while legacy logical type remains the active analytical contract.
        dominant = candidate if candidates[candidate] > present / 2 else baseline
    compatible = {
        "decimal": {"integer", "decimal"},
        "categorical": {"text"},
        "text": {"identifier", "text"},
    }.get(dominant, {dominant})
    if identifier:
        compatible = {"text", "identifier", "integer"}
    valid = ambiguous = incompatible = 0
    evidence_examples: list[tuple[int, str]] = []
    for (kind, needs_confirmation), count in outcomes.items():
        if kind in compatible and not needs_confirmation:
            valid += count
        else:
            if kind in compatible:
                ambiguous += count
            else:
                incompatible += count
            evidence_examples.extend(
                representatives.get((kind, needs_confirmation), ())
            )
    examples = [text for _, text in sorted(evidence_examples)[:5]]
    return TypeEvidence(
        dominant_type=dominant,
        role="identifier"
        if identifier
        else ROLES.get(dominant, "text" if dominant == "text" else "unknown"),
        valid=valid,
        missing=missing,
        incompatible=incompatible,
        ambiguous=ambiguous,
        parse_success_rate=valid / present if present else None,
        exceptions=examples,
        suggested_formats=sorted(formats),
        suggested_locales=sorted(locales),
        currency_symbols=sorted(currencies),
    )
