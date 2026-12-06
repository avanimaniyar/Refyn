import csv
import io
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

import openpyxl
import pandas as pd
from defusedxml import ElementTree as SafeXML
from defusedxml.common import DefusedXmlException
from openpyxl.utils.cell import coordinate_from_string
from openpyxl.utils.exceptions import InvalidFileException
from openpyxl.xml.constants import SHEET_MAIN_NS

from .schemas import FileFormat, ImportOptions
from .validation import ImportErrorResponse, Limits, check_cell, names_for

DELIMITERS = ",;\t|"
MISSING_FIELD = object()
XLSX_ERRORS = (
    BadZipFile,
    DefusedXmlException,
    ParseError,
    InvalidFileException,
    KeyError,
    ValueError,
    TypeError,
    IndexError,
    OverflowError,
    OSError,
    NotImplementedError,
)


@dataclass
class Parsed:
    options: ImportOptions
    frame: pd.DataFrame | None = None
    sheets: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def records(
    rows, options: ImportOptions, limits: Limits, *, variable_width: bool = False
) -> pd.DataFrame:
    header = None
    width = 0
    data: list[list[object]] = []
    for index, row in enumerate(rows, start=1):
        limits.shape(0, len(row))
        for value in row:
            check_cell(value)
        if options.header_row is not None and index <= options.header_row:
            if index == options.header_row:
                header = row
                width = len(row)
            continue
        if variable_width and options.header_row is None:
            width = max(width, len(row))
        elif options.header_row is None and not data:
            width = len(row)
        if variable_width and header is not None and len(row) > width:
            raise ImportErrorResponse(
                422,
                "UNNAMED_COLUMN",
                "There is worksheet data beyond the header columns.",
            )
        if not variable_width and len(row) != width:
            raise ImportErrorResponse(
                422,
                "ROW_WIDTH",
                "A record has a different number of fields.",
                record=index,
            )
        limits.shape(len(data) + 1, width)
        data.append(row)

    if (
        not width
        or not data
        or (variable_width and all(value is None for row in data for value in row))
    ):
        raise ImportErrorResponse(
            422,
            "EMPTY_DATASET",
            "There are no data rows with the selected header settings.",
        )
    names = (
        names_for(header)
        if header is not None
        else [f"Column {index + 1}" for index in range(width)]
    )
    if variable_width:
        data = [row + [None] * (width - len(row)) for row in data]
    return pd.DataFrame(data, columns=names, dtype=object)


def csv_text(raw: bytes, selection: str | None) -> tuple[str, str, list[str]]:
    if raw.startswith((b"PK\x03\x04", b"%PDF-", b"\xd0\xcf\x11\xe0")):
        raise ImportErrorResponse(
            415, "FORMAT_MISMATCH", "The contents do not look like CSV text."
        )
    encoding = selection or (
        "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    )
    try:
        text = raw.decode(encoding)
    except UnicodeError as exc:
        raise ImportErrorResponse(
            422,
            "INVALID_ENCODING",
            "The file cannot be decoded. Choose its encoding and retry.",
        ) from exc
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        raise ImportErrorResponse(
            415,
            "FORMAT_MISMATCH",
            "The file contains binary or unsupported control characters.",
        )
    stripped = text.strip()
    if not stripped:
        raise ImportErrorResponse(422, "EMPTY_DATASET", "There are no CSV records.")
    if stripped.startswith(("[", "{")) and stripped.endswith(("]", "}")):
        try:
            json.loads(stripped)
        except (ValueError, RecursionError):
            pass
        else:
            raise ImportErrorResponse(
                415,
                "FORMAT_MISMATCH",
                "This file contains JSON. Use a .json extension.",
            )
    return text, encoding, []


def detect_delimiter(text: str, header_row: int | None) -> tuple[str, list[str]]:
    sample = text[:65_536]
    if len(text) > len(sample) and "\n" in sample:
        sample = sample.rsplit("\n", 1)[0]
    candidates = []
    for delimiter in DELIMITERS:
        try:
            rows = csv.reader(
                io.StringIO(sample, newline=""), delimiter=delimiter, strict=True
            )
            widths = [
                len(row)
                for index, row in enumerate(rows, start=1)
                if index >= (header_row or 1)
            ]
        except csv.Error:
            continue
        if widths and widths[0] > 1 and all(width == widths[0] for width in widths):
            candidates.append(delimiter)
    if len(candidates) == 1:
        return candidates[0], []
    if candidates:
        return candidates[0], [
            "Multiple delimiters fit the sample. Verify the selected delimiter."
        ]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=DELIMITERS).delimiter
    except csv.Error:
        # Keep a detectable header delimiter so malformed rows still fail width validation.
        header = sample.splitlines()
        line = header[min((header_row or 1) - 1, len(header) - 1)] if header else ""
        counts = [
            len(next(csv.reader([line], delimiter=value), [])) for value in DELIMITERS
        ]
        delimiter = DELIMITERS[counts.index(max(counts))]
    return delimiter, [
        "Delimiter detection was inconclusive. Verify the preview or choose a delimiter."
    ]


def validate_csv_records(text: str, delimiter: str, limits: Limits) -> None:
    """Bound record width before csv.reader allocates a row, and reject bare quotes."""
    state = "start"
    fields = 1
    for char in text:
        if state == "quoted":
            if char == '"':
                state = "closed"
            continue
        if char == '"':
            if state in {"start", "closed"}:
                state = "quoted"
                continue
            raise ImportErrorResponse(
                422, "MALFORMED_CSV", "A CSV field contains an unescaped quote."
            )
        if char == delimiter:
            fields += 1
            limits.shape(0, fields)
            state = "start"
        elif char in "\r\n":
            fields = 1
            state = "start"
        elif state == "closed":
            raise ImportErrorResponse(
                422, "MALFORMED_CSV", "Unexpected text after a quoted CSV field."
            )
        else:
            state = "plain"
    if state == "quoted":
        raise ImportErrorResponse(
            422, "MALFORMED_CSV", "A quoted CSV field is not closed."
        )


def parse_csv(path: Path, options: ImportOptions, limits: Limits) -> Parsed:
    text, encoding, warnings = csv_text(path.read_bytes(), options.encoding)
    delimiter = options.delimiter
    if delimiter is None:
        delimiter, detected = detect_delimiter(text, options.header_row)
        warnings.extend(detected)
    validate_csv_records(text, delimiter, limits)
    effective = options.model_copy(
        update={"encoding": encoding, "delimiter": delimiter, "sheet": None}
    )
    try:
        frame = records(
            csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True),
            effective,
            limits,
        )
    except csv.Error as exc:
        raise ImportErrorResponse(
            422, "MALFORMED_CSV", "CSV quoting or field length is invalid."
        ) from exc
    warnings.append(
        "CSV values, including empty strings and text such as NA, are preserved as written."
    )
    if effective.header_row and effective.header_row > 1:
        warnings.append(
            "Records before the selected header are excluded from the dataset and retained in the source file."
        )
    return Parsed(effective, frame, warnings=warnings)


def json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ImportErrorResponse(
                422, "DUPLICATE_COLUMN_NAME", "A JSON record contains repeated keys."
            )
        result[key] = value
    return result


def reject_nonfinite(value: str) -> None:
    raise ValueError("Non-standard JSON number")


def parse_json(path: Path, limits: Limits) -> Parsed:
    object_count = 0

    def bounded_object(pairs):
        nonlocal object_count
        object_count += 1
        limits.shape(object_count, len(pairs))
        return json_object(pairs)

    try:
        records_json = json.loads(
            path.read_text(encoding="utf-8-sig"),
            object_pairs_hook=bounded_object,
            parse_float=Decimal,
            parse_constant=reject_nonfinite,
        )
    except UnicodeError as exc:
        raise ImportErrorResponse(
            422, "INVALID_ENCODING", "JSON files must be UTF-8."
        ) from exc
    except (ValueError, InvalidOperation, RecursionError) as exc:
        raise ImportErrorResponse(
            422, "MALFORMED_JSON", "This file does not contain valid JSON."
        ) from exc
    if not isinstance(records_json, list) or any(
        not isinstance(row, dict) for row in records_json
    ):
        raise ImportErrorResponse(
            422, "JSON_STRUCTURE", "Use a JSON array of flat objects."
        )
    limits.shape(len(records_json), 0)
    keys: dict[str, None] = {}
    for row in records_json:
        for key, value in row.items():
            if isinstance(value, (list, dict)):
                raise ImportErrorResponse(
                    422,
                    "JSON_STRUCTURE",
                    "Nested JSON arrays and objects are not supported.",
                )
            check_cell(value)
            if isinstance(value, str):
                try:
                    value.encode("utf-8")
                except UnicodeError as exc:
                    raise ImportErrorResponse(
                        422, "MALFORMED_JSON", "A JSON value contains invalid Unicode."
                    ) from exc
            keys[key] = None
            limits.shape(len(records_json), len(keys))
    if not records_json or not keys:
        raise ImportErrorResponse(
            422, "EMPTY_DATASET", "There are no tabular JSON records."
        )
    names = names_for(list(keys))
    data = [[row.get(name, MISSING_FIELD) for name in names] for row in records_json]
    warnings = []
    if any(len(row) != len(names) for row in records_json):
        warnings.append(
            "Missing JSON fields and explicit nulls both display as null. The stored dataset distinguishes them."
        )
    if any(
        isinstance(value, Decimal) or (type(value) is int and abs(value) >= 2**53)
        for row in records_json
        for value in row.values()
    ):
        warnings.append(
            "JSON decimals and large integers display as text to preserve their precision."
        )
    return Parsed(
        ImportOptions(header_row=None),
        pd.DataFrame(data, columns=names, dtype=object),
        warnings=warnings,
    )


def inspect_sheet(archive: ZipFile, member: str, limits: Limits) -> None:
    stack = []
    row_index = 0
    column_index = 0
    with archive.open(member) as content:
        for event, element in SafeXML.iterparse(content, events=("start", "end")):
            tag = element.tag
            if event == "start":
                if not stack and tag != f"{{{SHEET_MAIN_NS}}}worksheet":
                    raise ValueError("Invalid worksheet root")
                stack.append(element)
                if tag == f"{{{SHEET_MAIN_NS}}}row":
                    row = int(element.get("r", str(row_index + 1)))
                    if row <= row_index:
                        raise ValueError("Invalid worksheet row sequence")
                    row_index = row
                    column_index = 0
                    limits.shape(row_index, 0)
                if tag == f"{{{SHEET_MAIN_NS}}}c":
                    ref = element.get("r")
                    column = column_index + 1
                    if ref is not None:
                        letters, row = coordinate_from_string(ref)
                        column = openpyxl.utils.column_index_from_string(letters)
                        if row != row_index or column <= column_index:
                            raise ValueError("Invalid worksheet cell sequence")
                    column_index = column
                    limits.shape(row_index, column_index)
            else:
                stack.pop()
                if stack:
                    stack[-1].remove(element)


def check_workbook(path: Path, limits: Limits) -> None:
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if (
            len(entries) > 512
            or sum(entry.file_size for entry in entries) > limits.expanded
        ):
            raise ImportErrorResponse(
                413, "WORKBOOK_LIMIT", "The expanded workbook exceeds the safety limit."
            )
        names = {entry.filename.casefold() for entry in entries}
        if len(names) != len(entries) or "[content_types].xml" not in names:
            raise ValueError("Invalid workbook archive")
        if any(entry.flag_bits & 1 for entry in entries):
            raise ValueError("Encrypted workbook archive")
        types = archive.read("[Content_Types].xml").lower()
        if (
            b"macroenabled" in types
            or b"vbaproject" in types
            or any("vbaproject" in name for name in names)
        ):
            raise ImportErrorResponse(
                415, "UNSUPPORTED_FORMAT", "Macro-enabled workbooks are not supported."
            )


def trim_missing(row: tuple) -> list[object]:
    end = len(row)
    while end and row[end - 1] is None:
        end -= 1
    return list(row[:end])


def parse_workbook(path: Path, options: ImportOptions, limits: Limits) -> Parsed:
    try:
        check_workbook(path, limits)
        with path.open("rb") as source:
            workbook = openpyxl.load_workbook(
                source, read_only=True, data_only=True, keep_links=False
            )
            try:
                sheets = workbook.sheetnames
                if not sheets:
                    raise ValueError("No worksheets")
                effective = options.model_copy(
                    update={"delimiter": None, "encoding": None}
                )
                if options.sheet is None:
                    return Parsed(effective, sheets=sheets)
                if options.sheet not in sheets:
                    raise ImportErrorResponse(
                        422, "UNKNOWN_SHEET", "Choose a worksheet from this workbook."
                    )
                sheet = workbook[options.sheet]
                if not hasattr(sheet, "reset_dimensions"):
                    raise ImportErrorResponse(
                        422,
                        "UNSUPPORTED_SHEET",
                        "Choose a worksheet with tabular cells.",
                    )
                with ZipFile(path) as archive:
                    inspect_sheet(archive, sheet._worksheet_path, limits)
                sheet.reset_dimensions()
                frame = records(
                    (trim_missing(row) for row in sheet.values),
                    effective,
                    limits,
                    variable_width=True,
                )
                warnings = [
                    "Excel formulas are never executed. Only saved results are read; missing caches appear as null."
                ]
                if effective.header_row and effective.header_row > 1:
                    warnings.append(
                        "Rows before the selected header are excluded from the dataset and kept in the source."
                    )
                return Parsed(effective, frame, sheets, warnings)
            finally:
                workbook.close()
    except XLSX_ERRORS as exc:
        raise ImportErrorResponse(
            422, "INVALID_WORKBOOK", "The file is not a readable .xlsx workbook."
        ) from exc


def parse(
    path: Path, format: FileFormat, options: ImportOptions, limits: Limits
) -> Parsed:
    if format == "csv":
        return parse_csv(path, options, limits)
    if format == "json":
        return parse_json(path, limits)
    return parse_workbook(path, options, limits)
