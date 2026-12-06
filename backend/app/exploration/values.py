import math
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from app.ingestion.inference import DECIMAL, ISO_DATE
from app.ingestion.parsers import MISSING_FIELD

from .schemas import DisplayValue

NUMERICAL = {"integer", "decimal"}
TEMPORAL = {"date", "datetime"}
MISSING_LIKE = {"na", "n/a", "#n/a", "null", "none", "nan", "missing"}
ISO_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")


def missing(value: object) -> bool:
    return value is None or value is MISSING_FIELD


def missing_like(value: object) -> bool:
    return isinstance(value, str) and (
        not value.strip() or value.strip().casefold() in MISSING_LIKE
    )


def nonfinite(value: object) -> bool:
    return (isinstance(value, Decimal) and not value.is_finite()) or (
        isinstance(value, float) and not math.isfinite(value)
    )


def exact_key(value: object):
    # Strings and None can be used directly. Other types get explicit tags so
    # Python equality cannot merge True, 1, 1.0, Decimal('1'), and '1'.
    if isinstance(value, str) or value is None:
        return value
    if value is MISSING_FIELD:
        return ("absent",)
    if isinstance(value, Decimal):
        return ("decimal", str(value))
    if isinstance(value, float):
        return ("float", value.hex())
    if isinstance(value, (datetime, date, time)):
        return (type(value).__name__, value.isoformat(), getattr(value, "fold", 0))
    return (type(value).__name__, value)


def text_value(value: object) -> str:
    if missing(value):
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    return str(value)


def display(value: object, limit: int | None = 160) -> DisplayValue:
    if value is None:
        return DisplayValue(kind="null")
    if value is MISSING_FIELD:
        return DisplayValue(kind="absent")
    text = text_value(value)
    if isinstance(value, str):
        kind = "text" if value.strip() else "whitespace" if value else "empty"
    elif isinstance(value, bool):
        kind = "boolean"
    elif nonfinite(value):
        kind = "nonfinite"
    elif isinstance(value, int):
        kind = "integer"
    elif isinstance(value, (float, Decimal)):
        kind = "decimal"
    elif isinstance(value, timedelta):
        kind = "duration"
    else:
        kind = type(value).__name__
    truncated = limit is not None and len(text) > limit
    return DisplayValue(
        kind=kind, text=text[:limit] if truncated else text, truncated=truncated
    )


def number_value(value: object) -> Decimal | None:
    if isinstance(value, bool) or missing(value):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not DECIMAL.fullmatch(value):
            return None
    elif not isinstance(value, (int, float, Decimal)):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def binary64(value: object) -> float | None:
    decimal = number_value(value)
    if decimal is None:
        return None
    number = float(decimal)
    return number if math.isfinite(number) and (number != 0 or decimal == 0) else None


def exact_row(values: tuple[object, ...]) -> tuple:
    return tuple(exact_key(value) for value in values)


def boolean_value(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return {"true": True, "false": False}.get(value.strip().casefold())
    return None


def date_value(value: object, kind: str) -> date | datetime | None:
    if isinstance(value, datetime):
        return value if kind == "datetime" else None
    if isinstance(value, date):
        return value if kind == "date" else None
    if isinstance(value, str):
        text = value.strip()
        try:
            if kind == "date" and ISO_DATE.fullmatch(text):
                return date.fromisoformat(text)
            if kind == "datetime" and ISO_TIMESTAMP.match(text):
                return datetime.fromisoformat(text)
        except ValueError:
            pass
    return None


def aware(value: date | datetime) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None
