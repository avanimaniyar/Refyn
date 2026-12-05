"""Lossless, versioned JSON Lines codec for the supported ingestion values."""

import json
import math
import secrets
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from itertools import islice
from pathlib import Path

import numpy as np
import pandas as pd

from app.ingestion.parsers import MISSING_FIELD

FORMAT = "refyn-jsonl-1"


def new_id() -> str:
    return secrets.token_hex(16)


@dataclass(frozen=True)
class SnapshotColumn:
    id: str
    name: str


@dataclass(frozen=True)
class SnapshotRow:
    id: str
    values: tuple[object, ...]


@dataclass(frozen=True)
class Snapshot:
    columns: tuple[SnapshotColumn, ...]
    rows: tuple[SnapshotRow, ...]


def from_frame(
    frame: pd.DataFrame,
) -> tuple[tuple[SnapshotColumn, ...], Iterator[SnapshotRow]]:
    columns = tuple(SnapshotColumn(new_id(), name) for name in frame.columns)
    rows = (
        SnapshotRow(new_id(), row) for row in frame.itertuples(index=False, name=None)
    )
    return columns, rows


def encode_cell(value: object) -> object:
    if value is MISSING_FIELD:
        return {"type": "missing_field"}
    if isinstance(value, np.generic):
        value = value.item()
    if type(value) in {date, datetime, time}:
        return {
            "type": type(value).__name__,
            "value": value.isoformat(),
            "fold": getattr(value, "fold", 0),
        }
    if isinstance(value, timedelta):
        return {
            "type": "timedelta",
            "value": [value.days, value.seconds, value.microseconds],
        }
    if isinstance(value, Decimal):
        return {"type": "Decimal", "value": str(value)}
    if isinstance(value, float) and not math.isfinite(value):
        return {"type": "float", "value": str(value)}
    if type(value) in {str, bool, float, int, type(None)}:
        return value
    raise ValueError("Unsupported snapshot cell type")


def decode_cell(value: object) -> object:
    if not isinstance(value, dict):
        if type(value) not in {str, bool, float, int, type(None)}:
            raise ValueError("Invalid snapshot cell")
        return value
    match value.get("type"):
        case "missing_field":
            return MISSING_FIELD
        case "Decimal":
            return Decimal(value["value"])
        case "date":
            return date.fromisoformat(value["value"])
        case "datetime":
            return datetime.fromisoformat(value["value"]).replace(fold=value["fold"])
        case "time":
            return time.fromisoformat(value["value"]).replace(fold=value["fold"])
        case "timedelta":
            return timedelta(*value["value"])
        case "float":
            return {"inf": math.inf, "-inf": -math.inf, "nan": math.nan}[value["value"]]
        case _:
            raise ValueError("Unknown snapshot cell tag")


def json_line(value: object) -> bytes:
    return (
        json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + "\n"
    ).encode("utf-8")


def encode_snapshot(
    columns: tuple[SnapshotColumn, ...], rows: Iterable[SnapshotRow]
) -> Iterator[bytes]:
    if len({column.id for column in columns}) != len(columns):
        raise ValueError("Duplicate snapshot column identity")
    yield json_line(
        {"format": FORMAT, "columns": [[column.id, column.name] for column in columns]}
    )
    seen: set[str] = set()
    buffer = bytearray()
    for row in rows:
        if row.id in seen or len(row.values) != len(columns):
            raise ValueError("Invalid snapshot row identity or width")
        seen.add(row.id)
        buffer.extend(json_line([row.id, [encode_cell(value) for value in row.values]]))
        if len(buffer) >= 65_536:
            yield bytes(buffer)
            buffer.clear()
    if buffer:
        yield bytes(buffer)


def read_columns(stream) -> tuple[SnapshotColumn, ...]:
    header = json.loads(stream.readline())
    if header.get("format") != FORMAT:
        raise ValueError("Unknown snapshot format")
    return tuple(SnapshotColumn(*column) for column in header["columns"])


def read_snapshot(path: Path, *, start: int = 0, limit: int | None = None) -> Snapshot:
    with path.open(encoding="utf-8") as stream:
        columns = read_columns(stream)
        rows = []
        stop = start + limit if limit is not None else None
        for line in islice(stream, start, stop):
            row_id, values = json.loads(line)
            rows.append(
                SnapshotRow(row_id, tuple(decode_cell(value) for value in values))
            )
    return Snapshot(columns, tuple(rows))


def read_cell(path: Path, row_id: str, column_id: str) -> tuple[bool, bool, object]:
    with path.open(encoding="utf-8") as stream:
        columns = read_columns(stream)
        index = next(
            (i for i, column in enumerate(columns) if column.id == column_id), None
        )
        if index is None:
            return False, False, None
        prefix = f"[{json.dumps(row_id)},"
        for line in stream:
            if line.startswith(prefix):
                _, values = json.loads(line)
                return True, True, decode_cell(values[index])
    return True, False, None
