from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.ingestion.schemas import Column, Version

Identity = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Operator = Literal[
    "equals",
    "not_equals",
    "contains",
    "greater_than",
    "less_than",
    "is_missing",
    "is_not_missing",
]


class ExplorerColumn(Column):
    id: str


class DisplayValue(BaseModel):
    kind: Literal[
        "null",
        "absent",
        "empty",
        "whitespace",
        "text",
        "integer",
        "decimal",
        "boolean",
        "date",
        "datetime",
        "time",
        "duration",
        "nonfinite",
    ]
    text: str | None = None
    truncated: bool = False


class ColumnSummary(ExplorerColumn):
    readiness: dict[str, str] = Field(default_factory=dict)
    physical_missing: int = 0
    policy_missing: int = 0
    non_missing: int
    missing: int
    missing_percent: float | None
    distinct: int
    uniqueness_percent: float | None
    completeness_percent: float | None
    missing_like_text: int
    non_finite: int


class Bin(BaseModel):
    label: str
    count: int
    lower: float | None = None
    upper: float | None = None


class NumericStats(BaseModel):
    valid: int
    invalid: int
    mean: float | None = None
    median: float | None = None
    modes: list[float] = Field(default_factory=list)
    mode_count: int = 0
    mode_frequency: int = 0
    minimum: float | None = None
    maximum: float | None = None
    range: float | None = None
    sample_variance: float | None = None
    sample_standard_deviation: float | None = None
    q1: float | None = None
    q3: float | None = None
    iqr: float | None = None
    histogram: list[Bin] = Field(default_factory=list)
    note: str | None = None


class DateStats(BaseModel):
    valid: int
    invalid: int
    earliest: str | None = None
    latest: str | None = None
    distribution: list[Bin] = Field(default_factory=list)
    note: str | None = None


class Frequency(BaseModel):
    value: DisplayValue
    count: int
    percent: float


class TextStats(BaseModel):
    count: int
    minimum_length: int
    maximum_length: int
    mean_length: float


class ColumnProfile(BaseModel):
    dataset_id: str
    version_id: str
    column: ColumnSummary
    top_values: list[Frequency]
    remaining_distinct: int
    remaining_count: int
    text: TextStats | None = None
    numeric: NumericStats | None = None
    temporal: DateStats | None = None


class DatasetProfile(BaseModel):
    physical_missing_cells: int = 0
    policy_missing_cells: int = 0
    dataset_id: str
    filename: str
    source_bytes: int
    snapshot_bytes: int
    version: Version
    rows: int
    columns: int
    total_cells: int
    missing_cells: int
    non_missing_cells: int
    missing_percent: float | None
    duplicate_excess: int
    duplicate_group_rows: int
    duplicate_groups: int
    type_distribution: dict[str, int]
    column_summaries: list[ColumnSummary]


class PagingQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version_id: Identity
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = 25
    columns: list[Identity] | None = Field(default=None, min_length=1, max_length=100)
    sort_column: Identity | None = None
    direction: Literal["asc", "desc"] = "asc"

    @model_validator(mode="after")
    def valid_paging(self):
        if self.page_size not in {25, 50, 100}:
            raise ValueError("Page size must be 25, 50, or 100.")
        if self.columns is not None and len(set(self.columns)) != len(self.columns):
            raise ValueError("Projected columns must be unique.")
        return self


class RowsQuery(PagingQuery):
    highlight: bool = False
    issue_id: Identity | None = None
    search: str = Field(default="", max_length=128)
    filter_column: Identity | None = None
    operator: Operator | None = None
    value: str | None = Field(default=None, max_length=128)

    @model_validator(mode="after")
    def valid_filter(self):
        if (self.filter_column is None) != (self.operator is None):
            raise ValueError("A filter needs a column and an operator.")
        needs_value = self.operator not in {None, "is_missing", "is_not_missing"}
        if needs_value != (self.value is not None) or (
            self.operator == "contains" and not self.value
        ):
            raise ValueError("Provide a value only for a value-based filter.")
        return self


class PageRow(BaseModel):
    flags: dict[str, list[str]] = Field(default_factory=dict)
    id: str
    cells: list[DisplayValue]


class RowsPage(BaseModel):
    dataset_id: str
    version_id: str
    total_rows: int
    matching_rows: int
    page: int
    page_size: int
    schema_columns: list[ExplorerColumn]
    columns: list[ExplorerColumn]
    rows: list[PageRow]
