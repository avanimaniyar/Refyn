from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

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


class TypeEvidence(BaseModel):
    dominant_type: LogicalType
    role: str
    valid: int
    missing: int
    incompatible: int
    ambiguous: int
    parse_success_rate: float | None
    exceptions: list[str]
    suggested_formats: list[str]
    suggested_locales: list[str]
    currency_symbols: list[str]


class MissingPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    empty: bool = False
    whitespace: bool = False
    tokens: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("tokens")
    @classmethod
    def check_tokens(cls, tokens: list[str]) -> list[str]:
        if any(not token.strip() or len(token) > 128 for token in tokens):
            raise ValueError("Choose nonblank tokens of at most 128 characters.")
        if len(set(tokens)) != len(tokens):
            raise ValueError("Choose distinct tokens.")
        return tokens

    def matches(self, value: object) -> bool:
        return isinstance(value, str) and (
            (self.empty and value == "")
            or (self.whitespace and bool(value) and not value.strip())
            or value in self.tokens
        )


class Column(BaseModel):
    name: str
    logical_type: LogicalType
    storage_dtype: str
    type_source: Literal["inferred", "confirmed"] = "inferred"
    type_evidence: TypeEvidence | None = None
    missing_policy: MissingPolicy | None = None


class DatasetSummary(BaseModel):
    lineage: dict | None = None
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
    replacing_name: str | None = None


class ConfirmImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    staged_import_id: str = Field(min_length=32, max_length=32)
    revision: str = Field(min_length=32, max_length=32)
    add: bool = Field(default=False, strict=True)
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
    display_name: str | None = None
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
