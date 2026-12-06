from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FileFormat = Literal["csv", "xlsx", "json"]
LogicalType = Literal[
    "integer",
    "decimal",
    "boolean",
    "text",
    "categorical",
    "date",
    "datetime",
    "mixed",
    "uncertain",
]
Cell = str | int | float | bool | None


class ImportOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    delimiter: Literal[",", ";", "\t", "|"] | None = None
    encoding: Literal["utf-8-sig", "utf-16", "cp1252"] | None = None
    header_row: int | None = Field(default=1, ge=1, le=100, strict=True)
    sheet: str | None = Field(default=None, max_length=31)


class Column(BaseModel):
    name: str
    logical_type: LogicalType
    storage_dtype: str


class DatasetSummary(BaseModel):
    filename: str
    format: FileFormat
    size_bytes: int
    row_count: int
    column_count: int
    columns: list[Column]
    options: ImportOptions
    warnings: list[str]


class Preview(BaseModel):
    staged_import_id: str
    revision: str
    expires_at: datetime
    filename: str
    format: FileFormat
    sheets: list[str]
    options: ImportOptions
    dataset: DatasetSummary | None
    rows: list[list[Cell]]
    replacing: bool


class ConfirmImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    staged_import_id: str = Field(min_length=32, max_length=32)
    revision: str = Field(min_length=32, max_length=32)
    replace: bool = Field(default=False, strict=True)


class Version(BaseModel):
    id: str
    number: str
    parent_version_id: str | None
    created_at: datetime
    row_count: int
    column_count: int
    column_schema: list[Column] | None = None


class Dataset(DatasetSummary):
    id: str
    initial_version_id: str
    expires_at: datetime
    original_version: Version
    active_version: Version
    history_revision: int = 0
    can_undo: bool = False
    can_redo: bool = False


class SessionInfo(BaseModel):
    created_at: datetime
    last_activity_at: datetime
    idle_expires_at: datetime
    absolute_expires_at: datetime


class ActiveDataset(BaseModel):
    dataset: Dataset | None
    status: Literal["none", "active", "expired"]
    session: SessionInfo | None = None


class Sample(BaseModel):
    id: str
    name: str
    filename: str
    format: Literal["csv", "json"]
    synthetic: Literal[True] = True


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, int | str] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorDetail
