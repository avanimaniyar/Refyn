from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from app.exploration.schemas import ExplorerColumn
from app.ingestion.validation import ImportErrorResponse
from app.storage.snapshots import Snapshot

from .comparison import compare
from .engine import Draft
from .registry import Execution
from .schemas import OperationInfo, OperationTarget


class RestoreParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")


RESTORE = OperationInfo(
    id="restore_original",
    portability="dataset_bound",
    name="Restore original",
    category="history",
    description="Create a new version with the original dataset's contents.",
    schema_version=1,
    parameter_schema=RestoreParameters.model_json_schema(),
    input_requirements="The immutable original version in this workspace.",
    preconditions=["Review the candidate before applying."],
    effects=["rows", "columns", "values", "ordering", "types"],
    warnings=[],
    destructive=False,
)


def restore(
    parameters: dict[str, JsonValue],
    base: Snapshot,
    current: list[ExplorerColumn],
    original: Snapshot,
    original_columns: list[ExplorerColumn],
    original_id: str,
) -> Draft:
    try:
        RestoreParameters.model_validate(parameters)
    except ValidationError as exc:
        raise ImportErrorResponse(
            422, "INVALID_PARAMETERS", "Restore original takes no parameters."
        ) from exc
    changes, examples = compare(base, original, current, original_columns)
    before = {column.id: column for column in current}
    after = {column.id: column for column in original_columns}
    metadata_changes = sum(
        before[key].storage_dtype != after[key].storage_dtype
        for key in before.keys() & after.keys()
    )
    targets = [
        OperationTarget(
            column_id=key,
            before_name=before[key].name if key in before else None,
            after_name=after[key].name if key in after else None,
            logical_type=column.logical_type,
        )
        for key, column in (before | after).items()
    ]
    result = Execution(
        original,
        original_columns,
        targets,
        (
            "Applying restoration adds a version. Undo returns to the currently active snapshot.",
        ),
        {
            "Original rows": len(original.rows),
            "Original columns": len(original.columns),
            "Storage metadata changes": metadata_changes,
        },
    )
    return Draft(
        RESTORE,
        {"source_version_id": original_id},
        result,
        changes,
        examples,
        bool(metadata_changes),
    )
