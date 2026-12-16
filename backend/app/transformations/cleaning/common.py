from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.exploration.schemas import ExplorerColumn, Identity
from app.exploration.values import exact_key, number_value
from app.ingestion.inference import infer
from app.ingestion.validation import ImportErrorResponse, check_cell
from app.storage.snapshots import Snapshot, SnapshotRow

from ..registry import Execution, Operation, column_position
from ..schemas import OperationInfo, OperationTarget


def invalid(message: str) -> ImportErrorResponse:
    return ImportErrorResponse(422, "INCOMPATIBLE_TREATMENT", message)


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ColumnScope(Strict):
    column_id: Identity


class Value(Strict):
    kind: Literal["text", "number", "boolean", "null"]
    value: str = Field(default="", max_length=4096)

    def stored(self) -> object:
        match self.kind:
            case "text":
                return self.value
            case "boolean":
                if self.value in ("true", "false"):
                    return self.value == "true"
            case "null":
                if not self.value:
                    return None
            case "number":
                result = number_value(self.value)
                if (
                    result is not None
                    and abs(result.adjusted()) <= 4096
                    and abs(result.as_tuple().exponent) <= 4096
                ):
                    return (
                        result
                        if any(symbol in self.value for symbol in ".eE")
                        else int(result)
                    )
        raise invalid("Enter a value that matches its selected representation.")


def indexes(columns: list[ExplorerColumn], ids: list[str]) -> list[int]:
    if len(set(ids)) != len(ids):
        raise invalid("Select each column only once.")
    return [column_position(columns, key) for key in ids]


def output(
    base: Snapshot,
    columns: list[ExplorerColumn],
    rows: tuple[SnapshotRow, ...],
    targets: list[int],
    summary: dict[str, JsonValue],
    warnings: tuple[str, ...] = (),
    *,
    update: list[int] | None = None,
) -> Execution:
    metadata = columns.copy()
    for i in update or []:
        column = columns[i]
        if any(old is not new for old, new in zip(base.rows, rows, strict=True)):
            inferred = infer(
                pd.DataFrame(
                    {column.name: [row.values[i] for row in rows]}, dtype=object
                )
            )[0][0]
            metadata[i] = column.model_copy(
                update={
                    "logical_type": inferred.logical_type,
                    "type_source": "inferred",
                    "type_evidence": inferred.type_evidence,
                }
            )
    return Execution(
        Snapshot(base.columns, rows),
        metadata,
        [
            OperationTarget(
                column_id=columns[i].id,
                before_name=columns[i].name,
                after_name=columns[i].name,
                logical_type=metadata[i].logical_type,
            )
            for i in targets
        ],
        warnings,
        summary,
    )


def update_cells(
    base: Snapshot,
    i: int,
    change: Callable[[SnapshotRow, object], object],
) -> tuple[tuple[SnapshotRow, ...], int]:
    rows = []
    changed = 0
    text_bytes = 0
    for row in base.rows:
        old = row.values[i]
        new = change(row, old)
        if old is new or exact_key(old) == exact_key(new):
            rows.append(row)
        else:
            check_cell(new)
            if isinstance(new, str):
                text_bytes += len(new.encode("utf-8"))
                if text_bytes > 48 * 1024**2:
                    raise ImportErrorResponse(
                        413,
                        "SNAPSHOT_LIMIT",
                        "Changed text exceeds the cleaning memory budget.",
                    )
            rows.append(
                SnapshotRow(row.id, (*row.values[:i], new, *row.values[i + 1 :]))
            )
            changed += 1
    return tuple(rows), changed


def scoped[P: ColumnScope](params: P, columns: list[ExplorerColumn]) -> None:
    column_position(columns, params.column_id)


def register[P: BaseModel](
    key: str,
    name: str,
    category: str,
    description: str,
    params: type[P],
    validator: Callable[[P, list[ExplorerColumn]], None],
    operation: Callable[[P, Snapshot, list[ExplorerColumn]], Execution],
    *,
    destructive: bool = False,
    effects: tuple[Literal["rows", "columns", "values", "ordering", "types"], ...] = (
        "values",
        "types",
    ),
) -> Operation[P]:
    return Operation(
        OperationInfo(
            id=key,
            name=name,
            category=category,
            description=description,
            schema_version=2
            if key
            in {"convert_type", "parse_format_date", "fill_missing", "map_categories"}
            else 1,
            portability="conditional"
            if key in {"map_categories", "fill_missing", "treat_outliers"}
            else "column_bound",
            parameter_schema=params.model_json_schema(),
            input_requirements="Selected columns from the active version.",
            preconditions=["Review the candidate before applying."],
            effects=list(effects),
            warnings=[],
            destructive=destructive,
        ),
        params,
        validator,
        operation,
    )


def numeric_result(value: Decimal, *, text: bool = False) -> object:
    try:
        if (
            not value.is_finite()
            or abs(value.adjusted()) > 4096
            or abs(value.as_tuple().exponent) > 4096
        ):
            raise invalid(
                "The numerical result exceeds the supported precision or range."
            )
        result = (
            int(value)
            if value == value.to_integral_value() and abs(value.adjusted()) < 4000
            else value
        )
    except (InvalidOperation, OverflowError) as exc:
        raise invalid(
            "The numerical result exceeds the supported precision or range."
        ) from exc
    return str(result) if text else result
