import math
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd

from .parsers import MISSING_FIELD
from .schemas import Cell, Column, LogicalType

INTEGER = re.compile(r"[+-]?[0-9]+")
DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
AMBIGUOUS_DATE = re.compile(r"[0-9]{1,2}[/.-][0-9]{1,2}[/.-][0-9]{2,4}")
LEADING_ZERO = re.compile(r"[+-]?0[0-9]+")
IDENTIFIER = re.compile(
    r"(?:^|[^a-z])(?:id|identifier|zip|postal|sku|code)(?:$|[^a-z])", re.IGNORECASE
)


def logical_value(value: object) -> LogicalType:
    if isinstance(value, (bool, np.bool_)):
        return "boolean"
    if isinstance(value, (int, np.integer)):
        return "integer"
    if isinstance(value, (float, np.floating, Decimal)):
        return "decimal"
    if isinstance(value, datetime):
        return "datetime"
    if isinstance(value, date):
        return "date"
    if not isinstance(value, str):
        return "uncertain"
    text = value.strip()
    if text.casefold() in {"true", "false"}:
        return "boolean"
    if INTEGER.fullmatch(text):
        return "integer"
    if DECIMAL.fullmatch(text):
        return "decimal"
    try:
        if ISO_DATE.fullmatch(text):
            date.fromisoformat(text)
            return "date"
        if re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ]", text):
            datetime.fromisoformat(text)
            return "datetime"
    except ValueError:
        pass
    return "text"


def infer(frame: pd.DataFrame) -> tuple[list[Column], list[str]]:
    columns = []
    warnings: set[str] = set()
    for name, series in frame.items():
        values = [
            value
            for value in series
            if value is not None and value is not MISSING_FIELD and value != ""
        ]
        text = [value for value in values if isinstance(value, str)]
        kinds = {logical_value(value) for value in values}
        if any(AMBIGUOUS_DATE.fullmatch(value.strip()) for value in text):
            warnings.add("Ambiguous dates were preserved as text.")
        if any(LEADING_ZERO.fullmatch(value.strip()) for value in text):
            kind = "text" if len(text) == len(values) else "mixed"
            warnings.add("Leading-zero identifiers were preserved.")
        elif (
            text and IDENTIFIER.search(name) and kinds <= {"text", "integer", "decimal"}
        ):
            kind = "text" if len(text) == len(values) else "mixed"
        elif text and len(text) != len(values):
            kind = "mixed"
        elif not kinds:
            kind = "uncertain"
        elif kinds <= {"integer", "decimal"}:
            kind = "decimal" if "decimal" in kinds else "integer"
        elif len(kinds) == 1:
            kind = next(iter(kinds))
            if kind == "text" and len(text) >= 8:
                distinct = len(set(text))
                if 1 < distinct <= min(12, len(text) // 4) and all(
                    len(value) <= 64 for value in text
                ):
                    kind = "categorical"
        else:
            kind = "mixed"
        if kind in {"mixed", "uncertain"}:
            warnings.add(
                "Some columns have mixed or uncertain types. Review their original values."
            )
        columns.append(
            Column(name=name, logical_type=kind, storage_dtype=str(series.dtype))
        )
    return columns, sorted(warnings)


def preview_cell(value: object) -> Cell:
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        number = int(value)
        return number if abs(number) <= 2**53 - 1 else str(number)
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, Decimal):
        return str(value) if value.is_finite() else None
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    return (
        value[:512] + "…"
        if isinstance(value, str) and len(value) > 512
        else value
        if isinstance(value, str)
        else None
    )


def snapshot_cell(value: object) -> object:
    if isinstance(value, (Decimal, datetime, date, time, timedelta)):
        return {
            "type": type(value).__name__,
            "value": value.isoformat() if hasattr(value, "isoformat") else str(value),
        }
    if isinstance(value, (float, np.floating)) and not math.isfinite(value):
        return {"type": "float", "value": str(value)}
    if isinstance(value, np.generic):
        return value.item()
    return value
