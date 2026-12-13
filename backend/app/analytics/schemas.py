from typing import Literal

from pydantic import BaseModel

from app.exploration.schemas import Bin, ColumnProfile, DisplayValue, ExplorerColumn

CATEGORY_TYPES = {"categorical", "text", "boolean"}
MAX_BINS = 100
MAX_CATEGORIES = 30
MAX_GROUPS = 8
MAX_PERIODS = 1000
MAX_OUTLIER_EXAMPLES = 50
MAX_INSIGHTS = 40
MAX_SCATTER = 5000
MAX_MATRIX = 16

CategoryOrder = Literal["frequency", "asc", "desc"]
Interval = Literal["daily", "weekly", "monthly", "yearly"]
Aggregation = Literal["count", "sum", "mean", "median", "min", "max"]


class Versioned(BaseModel):
    dataset_id: str
    version_id: str


class AnalyticsLimits(BaseModel):
    bins: int = MAX_BINS
    categories: int = MAX_CATEGORIES
    scatter_points: int
    matrix_columns: int
    periods: int = MAX_PERIODS


class Summary(Versioned):
    total_rows: int
    columns: list[ColumnProfile]
    limits: AnalyticsLimits


class Coverage(BaseModel):
    total: int
    valid: int
    missing: int
    incompatible: int


class Observation(BaseModel):
    position: int
    value: float
    stored: DisplayValue


class Box(BaseModel):
    q1: float | None
    median: float | None
    q3: float | None
    iqr: float | None
    lower_fence: float | None
    upper_fence: float | None
    lower_whisker: float | None
    upper_whisker: float | None
    flagged: int | None
    examples: list[Observation]
    reason: str | None


class Distribution(Versioned):
    column: ExplorerColumn
    coverage: Coverage
    bins: list[Bin]
    box: Box


class Category(BaseModel):
    kind: Literal["value", "other", "missing"]
    value: DisplayValue | None = None
    count: int
    percent: float | None


class Categorical(Versioned):
    column: ExplorerColumn
    total: int
    distinct: int
    missing: int
    denominator: int
    omitted_distinct: int
    categories: list[Category]


class Point(BaseModel):
    x: float
    y: float
    position: int
    group: int | None = None


class Scatter(Versioned):
    x: ExplorerColumn
    y: ExplorerColumn
    group_column: ExplorerColumn | None = None
    coverage: Coverage
    points: list[Point]
    groups: list[Category]
    sampled: bool


class Correlation(BaseModel):
    excluded: int = 0
    interval: tuple[float, float] | None = None
    coefficient: float | None
    pairs: int
    reason: str | None = None


class Matrix(Versioned):
    method: str = "pearson"
    columns: list[ExplorerColumn]
    cells: list[list[Correlation]]


class Period(BaseModel):
    start: str
    rows: int
    valid: int
    value: float | int | None
    gap_before: bool = False


class Series(Versioned):
    date_column: ExplorerColumn
    measure: ExplorerColumn | None
    date_coverage: Coverage
    measure_coverage: Coverage | None
    timezone: Literal["UTC", "Offset-free", "Calendar dates"]
    interval: Interval
    aggregation: Aggregation
    periods: list[Period]
    unavailable_periods: int


class Insight(BaseModel):
    rule: str
    observation: str
    columns: list[ExplorerColumn]
    evidence: dict[str, int | float | str]
    limitation: str


class Insights(Versioned):
    items: list[Insight]
    correlation_columns: int
    numerical_columns: int
    omitted_insights: int
