from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.exploration.schemas import DisplayValue, ExplorerColumn, Identity
from app.ingestion.schemas import Dataset, LogicalType, Version


class TargetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: Identity
    version_id: Identity


class PreviewRequest(TargetRequest):
    operation: str = Field(min_length=1, max_length=64)
    parameters: dict[str, JsonValue]


class PreviewAction(TargetRequest):
    preview_id: Identity
    approve_redo_discard: bool = Field(default=False, strict=True)


class RenameParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    column_id: Identity
    new_name: str = Field(max_length=128)


class OperationInfo(BaseModel):
    portability: Literal["column_bound", "dataset_bound", "conditional"] = (
        "column_bound"
    )
    id: str
    name: str
    category: str
    group: Literal["Columns", "Rows", "Ordering", "Features"] | None = None
    description: str
    schema_version: int

    def supports_schema(self, version: int) -> bool:
        return version == self.schema_version or (
            version == 1
            and self.schema_version == 2
            and self.id
            in {"convert_type", "parse_format_date", "fill_missing", "map_categories"}
        )

    parameter_schema: dict[str, JsonValue]
    input_requirements: str
    preconditions: list[str]
    effects: list[Literal["rows", "columns", "values", "ordering", "types"]]
    warnings: list[str]
    destructive: bool


class StructuralLimits(BaseModel):
    filter_conditions: int
    sort_keys: int


class Operations(BaseModel):
    dataset_id: str
    version_id: str
    operations: list[OperationInfo]
    columns: list[ExplorerColumn]
    limits: StructuralLimits | None = None


class Shape(BaseModel):
    rows: int
    columns: int


ChangeKind = Literal[
    "cell",
    "row_added",
    "row_removed",
    "column_added",
    "column_removed",
    "column_renamed",
    "type",
    "row_order",
    "column_order",
    "duplicate_difference",
    "conversion_failure",
]


class EvidenceContext(BaseModel):
    column_id: str
    value: DisplayValue


class ChangeExample(BaseModel):
    kind: ChangeKind
    row_id: str | None = None
    position: int | None = None
    column_id: str | None = None
    before: DisplayValue | None = None
    after: DisplayValue | None = None
    context: EvidenceContext | None = None
    reason: str | None = None


class Changes(BaseModel):
    before: Shape
    after: Shape
    added_rows: int
    removed_rows: int
    added_columns: int
    removed_columns: int
    renamed_columns: int
    modified_cells: int
    changed_types: int
    affected_rows: int
    affected_columns: int
    row_order_changed: bool
    column_order_changed: bool


class OperationTarget(BaseModel):
    column_id: str
    before_name: str | None
    after_name: str | None
    logical_type: LogicalType | None = None


class TransformationPreview(BaseModel):
    impact: list[dict[str, JsonValue]] = Field(default_factory=list)
    preview_id: str
    dataset_id: str
    base_version: Version
    operation: OperationInfo
    parameters: dict[str, JsonValue]
    candidate: Shape
    changes: Changes
    examples: list[ChangeExample]
    warnings: list[str]
    created_at: datetime
    expires_at: datetime
    has_changes: bool
    redo_versions: int = 0
    summary: dict[str, JsonValue] = Field(default_factory=dict)


class InspectionValue(BaseModel):
    selector: str | None = None
    source_text: str | None = None
    row_id: str
    position: int
    value: DisplayValue
    count: int


class Inspection(BaseModel):
    dataset_id: str
    version_id: str
    column_id: str
    kind: str
    total: int
    page: int
    values: list[InspectionValue]
    note: str | None = None


class Applied(BaseModel):
    preview_id: str
    dataset: Dataset
