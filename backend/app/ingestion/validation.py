import os
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import cast

from app.profile import HOSTED_DEFAULTS, hosted

from .schemas import FileFormat


class ImportErrorResponse(Exception):
    def __init__(self, status: int, code: str, message: str, **details: int | str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details


def limit_from_env(name: str, default: int) -> int:
    if hosted():
        default = HOSTED_DEFAULTS.get(name, default)
    value = int(os.environ.get(f"REFYN_{name}", default))
    if value < 1:
        raise ValueError(f"REFYN_{name} must be positive")
    return value


@dataclass(frozen=True)
class Limits:
    upload: int = field(
        default_factory=lambda: limit_from_env("MAX_UPLOAD_BYTES", 20 * 1024**2)
    )
    rows: int = field(default_factory=lambda: limit_from_env("MAX_ROWS", 100_000))
    columns: int = field(default_factory=lambda: limit_from_env("MAX_COLUMNS", 100))
    cells: int = field(default_factory=lambda: limit_from_env("MAX_CELLS", 2_000_000))
    expanded: int = field(
        default_factory=lambda: limit_from_env("MAX_XLSX_BYTES", 64 * 1024**2)
    )
    preview_rows: int = field(
        default_factory=lambda: min(25, limit_from_env("PREVIEW_ROWS", 10))
    )
    snapshot: int = field(
        default_factory=lambda: limit_from_env("MAX_SNAPSHOT_BYTES", 48 * 1024**2)
    )
    clients: int = field(
        default_factory=lambda: limit_from_env("MAX_IMPORT_CLIENTS", 12)
    )

    session_bytes: int = field(
        default_factory=lambda: limit_from_env("MAX_SESSION_BYTES", 160 * 1024**2)
    )
    storage_bytes: int = field(
        default_factory=lambda: limit_from_env("MAX_RUNTIME_BYTES", 512 * 1024**2)
    )
    versions: int = field(default_factory=lambda: limit_from_env("MAX_VERSIONS", 20))
    pending: int = field(
        default_factory=lambda: limit_from_env("MAX_PENDING_PREVIEWS", 12)
    )
    idle_seconds: int = field(
        default_factory=lambda: limit_from_env("SESSION_IDLE_SECONDS", 7200)
    )
    absolute_seconds: int = field(
        default_factory=lambda: limit_from_env("SESSION_ABSOLUTE_SECONDS", 86400)
    )
    preview_seconds: int = field(
        default_factory=lambda: limit_from_env("PREVIEW_TTL_SECONDS", 900)
    )
    transform_filter_conditions: int = field(
        default_factory=lambda: min(
            32, limit_from_env("TRANSFORM_FILTER_CONDITIONS", 8)
        )
    )
    transform_sort_keys: int = field(
        default_factory=lambda: min(16, limit_from_env("TRANSFORM_SORT_KEYS", 5))
    )
    transform_preview_seconds: int = field(
        default_factory=lambda: limit_from_env("TRANSFORM_PREVIEW_TTL_SECONDS", 900)
    )
    analytics_matrix_columns: int = field(
        default_factory=lambda: max(
            2, min(16, limit_from_env("ANALYTICS_MATRIX_COLUMNS", 8))
        )
    )
    analytics_scatter_points: int = field(
        default_factory=lambda: min(
            5000, limit_from_env("ANALYTICS_SCATTER_POINTS", 5000)
        )
    )
    cleanup_seconds: int = field(
        default_factory=lambda: limit_from_env("CLEANUP_INTERVAL_SECONDS", 300)
    )

    def shape(self, rows: int, columns: int) -> None:
        if rows > self.rows or columns > self.columns or rows * columns > self.cells:
            raise ImportErrorResponse(
                413,
                "DATASET_LIMIT",
                "The dataset exceeds the row, column, or cell limit.",
                max_rows=self.rows,
                max_columns=self.columns,
                max_cells=self.cells,
            )


def source_identity(filename: str, size: int, limits: Limits) -> tuple[str, FileFormat]:
    filename = PurePath(filename.replace("\\", "/")).name
    extension = PurePath(filename).suffix.lower()
    if extension not in {".csv", ".xlsx", ".json"}:
        raise ImportErrorResponse(
            415, "UNSUPPORTED_FORMAT", "Choose a CSV, XLSX, or JSON file."
        )
    if not size:
        raise ImportErrorResponse(422, "EMPTY_FILE", "This file is empty.")
    if size > limits.upload:
        raise ImportErrorResponse(
            413,
            "UPLOAD_LIMIT",
            "The file exceeds the upload limit.",
            max_bytes=limits.upload,
        )
    safe_name = "".join(char for char in filename if char.isprintable())
    return safe_name[:200] if len(safe_name) <= 200 else safe_name[
        :190
    ] + extension, cast(FileFormat, extension[1:])


def names_for(header: list[object]) -> list[str]:
    names = [str(value) if value is not None else "" for value in header]
    if any(
        not name.strip() or len(name) > 128 or not name.isprintable() for name in names
    ):
        raise ImportErrorResponse(
            422,
            "INVALID_COLUMN_NAME",
            "Column names must contain 1 to 128 printable characters.",
        )
    if len({name.strip().casefold() for name in names}) != len(names):
        raise ImportErrorResponse(
            422, "DUPLICATE_COLUMN_NAME", "Column names must be unique."
        )
    return names


def check_cell(value: object) -> None:
    if isinstance(value, str) and len(value) > 65_536:
        raise ImportErrorResponse(
            413, "CELL_LIMIT", "A cell exceeds 65,536 characters."
        )
