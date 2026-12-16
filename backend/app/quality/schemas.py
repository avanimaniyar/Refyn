from typing import Literal

from pydantic import BaseModel, Field

from app.exploration.schemas import DisplayValue, ExplorerColumn

Category = Literal["completeness", "uniqueness", "consistency", "validity", "outliers"]
Severity = Literal["high", "medium", "low", "informational"]
Method = Literal["iqr", "zscore"]


class RuleMetric(BaseModel):
    id: str
    description: str
    numerator: int
    denominator: int


class Dimension(BaseModel):
    key: Literal["completeness", "uniqueness", "consistency", "validity"]
    score: float | None
    applicable: bool
    unavailable_reason: str | None = None
    weight: int
    effective_weight: float
    numerator: int
    denominator: int
    rules: list[RuleMetric]
    excluded_checks: list[str]
    explanation: str


class EvidenceValue(BaseModel):
    column_id: str
    value: DisplayValue


class Evidence(BaseModel):
    row_id: str
    position: int = Field(ge=1)
    values: list[EvidenceValue]


class Issue(BaseModel):
    id: str
    category: Category
    subtype: str
    title: str
    column_ids: list[str]
    affected: int
    applicable: int
    percent: float | None
    priority: Severity = "low"
    severity: Severity
    rule: str
    explanation: str
    scores: bool
    counts: dict[str, int] = Field(default_factory=dict)
    recommendation_ids: list[str]


class Recommendation(BaseModel):
    id: str
    issue_id: str
    action: str
    family: str
    column_ids: list[str]
    estimated_affected: int | None
    rationale: str
    preconditions: str
    risks: str
    alternatives: str


class Outlier(BaseModel):
    column_id: str
    method: Method
    threshold: float
    applicable: bool
    observations: int
    excluded: int
    flagged: int | None
    percent: float | None
    lower: float | None
    upper: float | None
    reason: str | None = None
    issue_id: str | None = None


class Assessment(BaseModel):
    physical_missing_cells: int = 0
    policy_missing_cells: int = 0
    dataset_id: str
    version_id: str
    methodology_version: str
    explanation: str
    score: float | None
    dimensions: list[Dimension]
    columns: list[ExplorerColumn]
    issues: list[Issue]
    missing_cells: int
    missing_percent: float | None
    missing_like: int
    empty_strings: int
    whitespace_only: int
    placeholder_tokens: int
    duplicate_excess: int
    duplicate_groups: int
    duplicate_group_rows: int


class IssueDetail(BaseModel):
    dataset_id: str
    version_id: str
    issue: Issue
    examples: list[Evidence]
    recommendations: list[Recommendation]


class Recommendations(BaseModel):
    dataset_id: str
    version_id: str
    recommendations: list[Recommendation]


class Outliers(BaseModel):
    dataset_id: str
    version_id: str
    method: Method
    columns: list[Outlier]
