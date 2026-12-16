from ast import expr
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from pydantic import BaseModel, JsonValue, ValidationError

from app.exploration.schemas import ExplorerColumn
from app.ingestion.validation import ImportErrorResponse, Limits, names_for
from app.storage.snapshots import Snapshot

from .schemas import ChangeExample, OperationInfo, OperationTarget, RenameParameters


@dataclass(frozen=True)
class Execution:
    snapshot: Snapshot
    columns: list[ExplorerColumn]
    targets: list[OperationTarget]
    warnings: tuple[str, ...] = ()
    summary: dict[str, JsonValue] = field(default_factory=dict)
    examples: tuple[ChangeExample, ...] = ()


@dataclass(frozen=True)
class Operation[Parameters: BaseModel]:
    info: OperationInfo
    parameters: type[Parameters]
    validate: Callable[[Parameters, list[ExplorerColumn]], None]
    execute: Callable[[Parameters, Snapshot, list[ExplorerColumn]], Execution]
    validate_limits: Callable[[Parameters, Limits], None] | None = None

    # Optional recipe hooks. Emit an AST expression so adapters can serialize
    # parameters as literals without interpolating executable text.
    fit: Callable[[Parameters, Snapshot, list[ExplorerColumn]], Parameters] | None = (
        None
    )
    pandas_expression: Callable[[Parameters], expr] | None = None

    def parse(self, raw: dict[str, JsonValue]) -> Parameters:
        try:
            return self.parameters.model_validate(raw)
        except ValidationError as exc:
            field = (
                str(exc.errors()[0]["loc"][0])
                if exc.errors()[0]["loc"]
                else "parameters"
            )
            if field not in self.parameters.model_fields:
                field = "parameters"
            raise ImportErrorResponse(
                422,
                "INVALID_PARAMETERS",
                "Check the operation parameters.",
                field=field,
            ) from exc


def column_position(columns: list[ExplorerColumn], column_id: str) -> int:
    for index, column in enumerate(columns):
        if column.id == column_id:
            return index
    raise ImportErrorResponse(
        422, "INVALID_TARGET", "Choose a column in the active version."
    )


def validate_rename(params: RenameParameters, columns: list[ExplorerColumn]) -> None:
    index = column_position(columns, params.column_id)
    names_for(
        [
            params.new_name if i == index else column.name
            for i, column in enumerate(columns)
        ]
    )


def execute_rename(
    params: RenameParameters, snapshot: Snapshot, columns: list[ExplorerColumn]
) -> Execution:
    index = column_position(columns, params.column_id)
    old = columns[index]
    snapshot_columns = list(snapshot.columns)
    snapshot_columns[index] = replace(snapshot_columns[index], name=params.new_name)
    metadata = columns.copy()
    metadata[index] = old.model_copy(update={"name": params.new_name})
    return Execution(
        Snapshot(tuple(snapshot_columns), snapshot.rows),
        metadata,
        [
            OperationTarget(
                column_id=old.id,
                before_name=old.name,
                after_name=params.new_name,
                logical_type=old.logical_type,
            )
        ],
    )


RENAME = Operation(
    info=OperationInfo(
        id="rename_column",
        name="Rename column",
        category="transform",
        group="Columns",
        description="Change the name of a column.",
        schema_version=1,
        parameter_schema=RenameParameters.model_json_schema(),
        input_requirements="Any column in the active version.",
        preconditions=[
            "The new name must contain 1 to 128 printable characters and be unique."
        ],
        effects=["columns"],
        warnings=[],
        destructive=False,
    ),
    parameters=RenameParameters,
    validate=validate_rename,
    execute=execute_rename,
)

OPERATIONS: dict[str, Operation[Any]] = {RENAME.info.id: RENAME}


def operation_for(key: str) -> Operation[Any]:
    try:
        return OPERATIONS[key]
    except KeyError as exc:
        raise ImportErrorResponse(
            422, "UNKNOWN_OPERATION", "Choose a supported operation."
        ) from exc
