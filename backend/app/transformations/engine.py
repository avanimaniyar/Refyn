from dataclasses import dataclass

from pydantic import JsonValue

from app.exploration.schemas import ExplorerColumn
from app.ingestion.validation import ImportErrorResponse, Limits, check_cell, names_for
from app.storage.snapshots import Snapshot

from .comparison import EXAMPLES, compare
from .registry import Execution, operation_for
from .schemas import ChangeExample, Changes, OperationInfo, PreviewRequest


@dataclass(frozen=True)
class Draft:
    operation: OperationInfo
    parameters: dict[str, JsonValue]
    execution: Execution
    changes: Changes
    examples: list[ChangeExample]
    metadata_changed: bool = False

    @property
    def has_changes(self) -> bool:
        return bool(
            self.changes.affected_rows
            or self.changes.affected_columns
            or self.metadata_changed
        )


def execute(
    request: PreviewRequest,
    base: Snapshot,
    columns: list[ExplorerColumn],
    limits: Limits,
) -> Draft:
    operation = operation_for(request.operation)
    parameters = operation.parse(request.parameters)
    if operation.validate_limits is not None:
        operation.validate_limits(parameters, limits)
    operation.validate(parameters, columns)
    try:
        result = operation.execute(parameters, base, columns)
    except ImportErrorResponse:
        raise
    except Exception as exc:
        raise ImportErrorResponse(
            500, "EXECUTION_FAILED", "The operation could not generate a candidate."
        ) from exc
    snapshot = result.snapshot
    limits.shape(len(snapshot.rows), len(snapshot.columns))
    names_for([column.name for column in snapshot.columns])
    if [(c.id, c.name) for c in result.columns] != [
        (c.id, c.name) for c in snapshot.columns
    ]:
        raise ImportErrorResponse(
            500, "EXECUTION_FAILED", "The operation returned invalid column metadata."
        )
    if snapshot.rows is not base.rows:
        for row in snapshot.rows:
            if len(row.values) != len(snapshot.columns):
                raise ImportErrorResponse(
                    500,
                    "EXECUTION_FAILED",
                    "The operation returned an invalid row shape.",
                )
            for value in row.values:
                check_cell(value)
    if len({row.id for row in snapshot.rows}) != len(snapshot.rows) or len(
        {column.id for column in snapshot.columns}
    ) != len(snapshot.columns):
        raise ImportErrorResponse(
            500, "EXECUTION_FAILED", "The operation returned duplicate identities."
        )
    changes, evidence = compare(base, snapshot, columns, result.columns)
    described_rows = {
        (item.kind, item.row_id)
        for item in result.examples
        if item.kind in {"row_removed", "row_order"}
    }
    evidence = [
        item for item in evidence if (item.kind, item.row_id) not in described_rows
    ]
    return Draft(
        operation.info,
        parameters.model_dump(mode="json"),
        result,
        changes,
        [*result.examples, *evidence][:EXAMPLES],
    )
