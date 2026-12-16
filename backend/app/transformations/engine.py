from dataclasses import dataclass, replace

from pydantic import JsonValue

from app.exploration.schemas import ExplorerColumn
from app.ingestion.type_evidence import evidence as infer_evidence
from app.ingestion.validation import ImportErrorResponse, Limits, check_cell, names_for
from app.storage.snapshots import Snapshot

from .comparison import EXAMPLES, compare
from .preparation import Preparation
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
    *,
    reuse: bool = False,
) -> Draft:
    operation = operation_for(request.operation)
    raw_parameters = request.parameters
    # Single-column operations accept an exact column name as a portable binding.
    if (
        "column_name" in raw_parameters
        and "column_id" in operation.parameters.model_fields
    ):
        name = raw_parameters["column_name"]
        if not isinstance(name, str) or "column_id" in raw_parameters:
            raise ImportErrorResponse(
                422, "INVALID_TARGET", "Choose an exact column name or ID."
            )
        matches = [column.id for column in columns if column.name == name]
        if len(matches) != 1:
            raise ImportErrorResponse(
                422, "INVALID_TARGET", "The named column is unavailable or ambiguous."
            )
        raw_parameters = {
            key: value for key, value in raw_parameters.items() if key != "column_name"
        }
        raw_parameters["column_id"] = matches[0]
    parameters = operation.parse(raw_parameters)
    if operation.validate_limits is not None:
        operation.validate_limits(parameters, limits)
    operation.validate(parameters, columns)
    try:
        if isinstance(parameters, Preparation):
            parameters._version = request.version_id
            parameters._limits = limits
        if operation.fit:
            if reuse and request.operation == "derive_column":
                from .features import reuse_fit

                reuse_fit(parameters)
            else:
                parameters = operation.fit(parameters, base, columns)
        result = operation.execute(parameters, base, columns)
    except ImportErrorResponse:
        raise
    except Exception as exc:
        raise ImportErrorResponse(
            500, "EXECUTION_FAILED", "The operation could not generate a candidate."
        ) from exc
    snapshot = result.snapshot
    if len(snapshot.rows) != len(base.rows):
        # Evidence counts belong to this version's rows. Keep the active
        # logical schema and confirmation status independent of suggestions.
        result = replace(
            result,
            columns=[
                column.model_copy(
                    update={
                        "type_evidence": infer_evidence(
                            (row.values[i] for row in snapshot.rows),
                            column.logical_type,
                            column.type_evidence.role == "identifier",
                        )
                    }
                )
                if column.type_evidence
                else column
                for i, column in enumerate(result.columns)
            ],
        )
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
        metadata_changed=request.operation == "set_missing_policy"
        and columns != result.columns,
    )
