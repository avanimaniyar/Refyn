"""Shared, explicit parsers for stored values and conversion previews."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

INTEGER = re.compile(r"[+-]?[0-9]+")
DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
LEADING_ZERO = re.compile(r"[+-]?0[0-9]+")
ISO_DATE = re.compile(r"([0-9]{4})-([0-9]{1,2})-([0-9]{1,2})")
LOCAL_DATE = re.compile(r"([0-9]{1,2})([/.-])([0-9]{1,2})\2([0-9]{4})")
ISO_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?"
)
NumericLocale = Literal["plain", "en_US", "de_DE", "fr_FR"]
DateFormat = Literal["iso", "dmy", "mdy"]
SEPARATORS = {"en_US": (",", "."), "de_DE": (".", ","), "fr_FR": (" ", ",")}
CURRENCIES = "$€£¥₹"
FRENCH_SPACES = str.maketrans("\u00a0\u202f", "  ")


def parse_date_text(value: str, pattern: DateFormat) -> date:
    text = value.strip()
    if pattern == "iso" and (match := ISO_DATE.fullmatch(text)):
        return date(*map(int, match.groups()))
    if pattern != "iso" and (match := LOCAL_DATE.fullmatch(text)):
        first, _, second, year = match.groups()
        day, month = (first, second) if pattern == "dmy" else (second, first)
        return date(int(year), int(month), int(day))
    raise ValueError("The value does not match the selected calendar format.")


def date_formats(text: str) -> list[DateFormat]:
    formats: list[DateFormat] = []
    options: tuple[DateFormat, ...] = ("iso", "dmy", "mdy")
    for pattern in options:
        try:
            parse_date_text(text, pattern)
        except ValueError:
            continue
        formats.append(pattern)
    return formats


def ambiguous_date(text: str, formats: list[DateFormat]) -> bool:
    return len(formats) > 1 and parse_date_text(text, formats[0]) != parse_date_text(
        text, formats[1]
    )


def parse_datetime_text(value: str) -> datetime:
    text = value.strip()
    if not ISO_TIMESTAMP.fullmatch(text):
        raise ValueError("Expected an ISO timestamp with an optional UTC offset.")
    return datetime.fromisoformat(text)


def parse_boolean(value: object, *, extended: bool = False) -> bool | None:
    if isinstance(value, bool):
        return value
    if not isinstance(value, str):
        return None
    text = value.strip().casefold()
    if text in ("true", "false"):
        return text == "true"
    if extended:
        if text in ("yes", "y", "on", "1"):
            return True
        if text in ("no", "n", "off", "0"):
            return False
    return None


def parse_number_text(
    value: str,
    locale: NumericLocale = "plain",
    *,
    currency: str | None = None,
    percent: Literal["reject", "fraction", "points"] = "reject",
    accounting: bool = False,
) -> Decimal | None:
    text = value.strip()
    negative = accounting and text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
        if text.startswith(("+", "-")):
            return None
    has_percent = text.endswith("%")
    if has_percent:
        if percent == "reject":
            return None
        text = text[:-1].rstrip()
    if currency and not has_percent:
        if text.startswith(currency):
            text = text[1:].strip()
        elif text.endswith(currency):
            text = text[:-1].strip()
        elif text[:1] in ("+", "-") and text[1:].startswith(currency):
            text = text[0] + text[2:].lstrip()
    if negative and text.startswith(("+", "-")):
        return None
    if locale == "fr_FR":
        text = text.translate(FRENCH_SPACES)
    if locale != "plain":
        group, point = map(re.escape, SEPARATORS[locale])
        whole = rf"(?:[0-9]+|[0-9]{{1,3}}(?:{group}[0-9]{{3}})+)"
        if not re.fullmatch(
            rf"[+-]?(?:{whole}(?:{point}[0-9]*)?|{point}[0-9]+)(?:[eE][+-]?[0-9]+)?",
            text,
        ):
            return None
        group, point = SEPARATORS[locale]
        text = text.replace(group, "").replace(point, ".")
    if not DECIMAL.fullmatch(text):
        return None
    try:
        number = Decimal(text)
        if has_percent and percent == "fraction":
            sign, digits, exponent = number.as_tuple()
            number = Decimal((sign, digits, exponent - 2))
        return number.copy_negate() if negative else number
    except InvalidOperation:
        return None
