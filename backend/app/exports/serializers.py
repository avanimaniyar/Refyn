import csv
import json
import math
import re
import unicodedata
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO, TextIOWrapper
from typing import Literal
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet._writer import WorksheetWriter
from openpyxl.writer.excel import ExcelWriter

from app.ingestion.parsers import MISSING_FIELD
from app.ingestion.validation import ImportErrorResponse, limit_from_env
from app.storage.snapshots import Snapshot

DataFormat = Literal["csv", "xlsx", "json"]
Delimiter = Literal[",", ";", "\t"]


def max_export_bytes() -> int:
    return limit_from_env("MAX_EXPORT_BYTES", 32 * 1024**2)


def max_xlsx_cells() -> int:
    return limit_from_env("MAX_EXPORT_XLSX_CELLS", 200_000)


XLSX_ILLEGAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


class BoundedBuffer(BytesIO):
    def write(self, data: bytes) -> int:
        if self.tell() + len(data) > max_export_bytes():
            raise ImportErrorResponse(
                413,
                "EXPORT_LIMIT",
                "The artifact exceeds the download size limit.",
                max_bytes=max_export_bytes(),
            )
        return super().write(data)


def missing(value: object) -> bool:
    return value is None or value is MISSING_FIELD


def text(value: object) -> str:
    if missing(value):
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    return str(value)


def spreadsheet_text(value: str) -> str:
    for char in value:
        if char in "\t\r\n":
            return "'" + value
        if char.isspace() or unicodedata.category(char) in {"Cc", "Cf"}:
            continue
        return "'" + value if char in "=+-@" else value
    return value


def csv_artifact(
    snapshot: Snapshot, delimiter: Delimiter, headers: bool, bom: bool
) -> bytes:
    with BoundedBuffer() as buffer:
        wrapper = TextIOWrapper(
            buffer, encoding="utf-8-sig" if bom else "utf-8", newline=""
        )
        try:
            if bom:
                wrapper.write("")
            writer = csv.writer(wrapper, delimiter=delimiter, lineterminator="\r\n")
            if headers:
                writer.writerow(
                    spreadsheet_text(column.name) for column in snapshot.columns
                )
            for row in snapshot.rows:
                writer.writerow(
                    spreadsheet_text(value) if isinstance(value, str) else text(value)
                    for value in row.values
                )
            wrapper.flush()
            return buffer.getvalue()
        finally:
            wrapper.detach()


def json_value(value: object) -> str:
    if isinstance(value, Decimal):
        return str(value) if value.is_finite() else json.dumps(str(value))
    if isinstance(value, float) and not math.isfinite(value):
        return json.dumps(str(value))
    if isinstance(value, (date, datetime, time, timedelta)):
        value = text(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def json_records(snapshot: Snapshot, pretty: bool) -> Iterable[bytes]:
    yield b"["
    for i, row in enumerate(snapshot.rows):
        if i:
            yield b","
        if pretty:
            yield b"\n  "
        fields = [
            json_value(column.name) + (": " if pretty else ":") + json_value(value)
            for column, value in zip(snapshot.columns, row.values, strict=True)
            if value is not MISSING_FIELD
        ]
        if pretty and fields:
            record = "{\n    " + ",\n    ".join(fields) + "\n  }"
        else:
            record = "{" + ",".join(fields) + "}"
        yield record.encode("utf-8")
    yield b"\n]\n" if pretty and snapshot.rows else b"]\n"


def xlsx_compatible(value: object):
    if missing(value):
        return None
    if isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value if abs(value) <= 999_999_999_999_999 else str(value)
    if isinstance(value, (Decimal, float)):
        if isinstance(value, float):
            if not math.isfinite(value):
                return str(value)
            decimal = Decimal(str(value))
        else:
            decimal = value
        if (
            not decimal.is_finite()
            or (decimal.is_zero() and decimal.is_signed())
            or (
                decimal
                and not (Decimal("1e-307") <= abs(decimal) <= Decimal("9.99e307"))
            )
        ):
            return str(value)
        number = float(decimal)
        return number if Decimal(format(number, ".15g")) == decimal else str(value)
    if isinstance(value, datetime):
        if (
            value.utcoffset() is None
            and value.microsecond % 1000 == 0
            and value.date() >= date(1900, 1, 1)
        ):
            return value
    elif isinstance(value, date) and value >= date(1900, 1, 1):
        return value
    return text(value)


def xlsx_text(value: str) -> str:
    safe = XLSX_ILLEGAL.sub(lambda match: f"\\u{ord(match[0]):04x}", value)
    if len(safe) > 32_767:
        raise ImportErrorResponse(
            422,
            "XLSX_TEXT_LIMIT",
            "A text cell exceeds Excel's character limit. Choose JSON instead.",
        )
    return safe


class MemoryWorkbookWriter(ExcelWriter):
    def write_worksheet(self, sheet) -> None:
        # This workbook has one plain worksheet, with no drawings or external links.
        # Supply an explicit bounded stream so openpyxl does not create a scratch file.
        with BoundedBuffer() as xml:
            writer = WorksheetWriter(sheet, out=xml)
            writer.write()
            sheet._rels = writer._rels
            self._archive.writestr(sheet.path[1:], xml.getvalue())
            self.manifest.append(sheet)


def xlsx_artifact(snapshot: Snapshot, title: str, version: str) -> bytes:
    if (len(snapshot.rows) + 1) * len(snapshot.columns) > max_xlsx_cells():
        raise ImportErrorResponse(
            413,
            "EXPORT_LIMIT",
            "This workbook exceeds the cell limit. Choose CSV or JSON.",
            max_cells=max_xlsx_cells(),
        )
    workbook = Workbook()
    try:
        sheet = workbook.active
        sheet.title = f"Data {version}"[:31]
        workbook.properties.title = xlsx_text(title)
        workbook.properties.subject = f"Refyn export {version}"
        header_font = Font(bold=True, color="FFFFFF")
        header_fill = PatternFill("solid", fgColor="4A343C")
        for index, column in enumerate(snapshot.columns, 1):
            cell = sheet.cell(1, index, xlsx_text(column.name))
            cell.data_type = "s"
            cell.font, cell.fill = header_font, header_fill
        widths = [len(column.name) for column in snapshot.columns]
        for row_index, row in enumerate(snapshot.rows, 2):
            for index, value in enumerate(row.values, 1):
                result = xlsx_compatible(value)
                if result is None:
                    continue
                cell = sheet.cell(
                    row_index,
                    index,
                    xlsx_text(result) if isinstance(result, str) else result,
                )
                if isinstance(result, str):
                    # Override openpyxl's formula and error-token inference.
                    cell.data_type = "s"
                if row_index <= 101:
                    widths[index - 1] = max(widths[index - 1], len(str(result)))
        for index, width in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(index)].width = min(
                46, max(12, width + 2)
            )
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = (
            f"A1:{get_column_letter(len(snapshot.columns))}{len(snapshot.rows) + 1}"
        )
        with BoundedBuffer() as buffer:
            with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
                MemoryWorkbookWriter(workbook, archive).write_data()
            return buffer.getvalue()
    finally:
        workbook.close()
