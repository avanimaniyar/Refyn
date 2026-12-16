import json
import re
from pathlib import PurePath

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from app.api.exploration import reads
from app.api.history import comparison
from app.api.imports import owner_token
from app.exploration.schemas import Identity
from app.exports.bundle import history_records, make_bundle, unsupported, workflow
from app.exports.report import report
from app.exports.serializers import (
    BoundedBuffer,
    DataFormat,
    Delimiter,
    csv_artifact,
    json_records,
    max_export_bytes,
    max_xlsx_cells,
    xlsx_artifact,
)
from app.ingestion.schemas import Dataset, Version
from app.ingestion.validation import ImportErrorResponse

router = APIRouter(prefix="/datasets/{dataset_id}/exports")
WARNINGS = {
    "csv": [
        "Nulls, absent fields and empty strings are all exported as empty fields.",
        "Potential spreadsheet formulas in text and headers receive a leading apostrophe. Spreadsheet apps may infer dates or numbers from unescaped text.",
    ],
    "xlsx": [
        "Nulls, absent fields and empty text can all appear as blank cells. Text is stored as literal text, including formula-like strings.",
        "Numbers beyond Excel’s safe precision or range, offset-aware timestamps, dates outside the supported calendar and sub-millisecond times are written as text. Numeric formatting and decimal scale may change.",
        "Characters forbidden by Excel XML are written as visible Unicode escapes.",
    ],
    "json": [
        "Absent fields are omitted and nulls remain null. Decimals are written as JSON numbers. Readers that use binary64 may round large or high-precision numbers.",
        "Dates, times, durations and non-finite numbers are serialized as strings. Empty datasets export as an empty array without a separate schema.",
    ],
    "history": [
        "User-defined parameters and operation summaries may contain sensitive values.",
    ],
    "replay": [
        "Requires the exact original source, Python 3.15 and the listed dependencies. The bundle contains identifiers and potentially sensitive operation parameters.",
        "Output is Refyn tagged JSON Lines. The script verifies the source and result fingerprints before writing a new output file.",
    ],
}
TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "json": "application/json",
    "html": "text/html; charset=utf-8",
    "zip": "application/zip",
}


class Capabilities(BaseModel):
    dataset: Dataset
    versions: list[Version]
    quality_score: float | None
    warnings: dict[str, list[str]]
    replay_unsupported: list[str]
    xlsx_available: bool
    max_artifact_bytes: int
    max_xlsx_cells: int


def download(
    payload: bytes, dataset: Dataset, extension: str, label: str = ""
) -> Response:
    stem = (
        re.sub(r"[^A-Za-z0-9_-]+", "-", PurePath(dataset.filename).stem).strip("-_")[
            :72
        ]
        or "dataset"
    )
    filename = f"refyn-{stem}-{dataset.active_version.number}{label}.{extension}"
    if len(payload) > max_export_bytes():
        raise ImportErrorResponse(
            413,
            "EXPORT_LIMIT",
            "The artifact exceeds the download size limit.",
            max_bytes=max_export_bytes(),
        )
    return Response(
        payload,
        media_type=TYPES[extension],
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Refyn-Version": dataset.active_version.number,
        },
    )


def selection(service, token, dataset_id, version_id):
    with service.store.lock:
        _, _, manifest = service.store.owned_dataset(token, dataset_id)
        selected = version_id or manifest.active_id
        return service.store.retained_metadata(token, dataset_id, selected)


@router.get("", response_model=Capabilities)
def capabilities(
    dataset_id: Identity,
    request: Request,
    response: Response,
    version_id: Identity | None = None,
):
    service = reads(request, response)
    token = owner_token(request)
    with service.store.lock:
        _, active, manifest = service.store.owned_dataset(token, dataset_id)
        dataset = selection(service, token, dataset_id, version_id)
        selected = dataset.active_version
        unsupported_operations = unsupported(
            history_records(active.path, manifest, selected.id)
        )
        if dataset.lineage:
            unsupported_operations.append(
                "Derived dataset requires two source snapshots. Exact replay is unavailable."
            )
    score = service.quality(
        token, dataset_id, selected.id, historical=True
    ).assessment.score
    service.store.retained_metadata(token, dataset_id, selected.id)
    return Capabilities(
        dataset=dataset,
        versions=manifest.versions,
        quality_score=score,
        warnings=WARNINGS,
        replay_unsupported=unsupported_operations,
        max_artifact_bytes=max_export_bytes(),
        max_xlsx_cells=max_xlsx_cells(),
        xlsx_available=(selected.row_count + 1) * selected.column_count
        <= max_xlsx_cells(),
    )


@router.get("/data")
def data(
    dataset_id: Identity,
    request: Request,
    response: Response,
    format: DataFormat,
    version_id: Identity | None = None,
    delimiter: Delimiter | None = None,
    headers: bool | None = None,
    bom: bool | None = None,
    pretty: bool | None = None,
):
    service = reads(request, response)
    token = owner_token(request)
    dataset = selection(service, token, dataset_id, version_id)
    selected = dataset.active_version
    if (
        format != "csv"
        and any(value is not None for value in (delimiter, headers, bom))
    ) or (format != "json" and pretty is not None):
        raise ImportErrorResponse(
            422, "EXPORT_OPTIONS", "Choose options for the selected format."
        )
    if (
        format == "xlsx"
        and (selected.row_count + 1) * selected.column_count > max_xlsx_cells()
    ):
        raise ImportErrorResponse(
            413,
            "EXPORT_LIMIT",
            "This workbook exceeds the cell limit. Choose CSV or JSON.",
            max_cells=max_xlsx_cells(),
        )
    with service.expensive():
        snapshot = service.store.read_version(token, dataset_id, selected.id)
        if format == "csv":
            payload = csv_artifact(
                snapshot, delimiter or ",", headers is not False, bom is True
            )
        elif format == "xlsx":
            payload = xlsx_artifact(snapshot, dataset.filename, selected.number)
        else:
            with BoundedBuffer() as buffer:
                for chunk in json_records(snapshot, pretty is True):
                    buffer.write(chunk)
                payload = buffer.getvalue()
        service.store.retained_metadata(token, dataset_id, selected.id)
        return download(payload, dataset, format)


@router.get("/quality-report")
def quality_report(
    dataset_id: Identity,
    request: Request,
    response: Response,
    version_id: Identity | None = None,
):
    service = reads(request, response)
    token = owner_token(request)
    with service.store.lock:
        _, active, manifest = service.store.owned_dataset(token, dataset_id)
        dataset = selection(service, token, dataset_id, version_id)
        selected = dataset.active_version.id
        operations = history_records(active.path, manifest, selected)
    compared = comparison(
        dataset_id, request, response, before=manifest.original_id, after=selected
    )
    quality = service.quality(token, dataset_id, selected, historical=True)
    with service.expensive():
        payload = report(dataset, quality, compared, operations, service.store.clock())
        service.store.retained_metadata(token, dataset_id, selected)
        return download(payload, dataset, "html", "-quality")


@router.get("/history")
def versions(
    dataset_id: Identity,
    request: Request,
    response: Response,
    version_id: Identity | None = None,
):
    service = reads(request, response)
    token = owner_token(request)
    with service.store.lock:
        _, active, manifest = service.store.owned_dataset(token, dataset_id)
        dataset = selection(service, token, dataset_id, version_id)
        selected = dataset.active_version.id
        records = history_records(active.path, manifest, selected)
    with service.expensive():
        payload = json.dumps(
            {
                "schema_version": 1,
                "dataset_id": dataset_id,
                "filename": dataset.filename,
                "source_format": "derived" if dataset.lineage else dataset.format,
                **({"lineage": dataset.lineage} if dataset.lineage else {}),
                "import_options": dataset.options.model_dump(mode="json"),
                "original_version": dataset.original_version.model_dump(mode="json"),
                "selected_version": dataset.active_version.model_dump(mode="json"),
                "operations": [record.model_dump(mode="json") for record in records],
                "warnings": WARNINGS["history"],
            },
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        ).encode()
        service.store.retained_metadata(token, dataset_id, selected)
        return download(payload, dataset, "json", "-history")


@router.get("/replay")
def replay(
    dataset_id: Identity,
    request: Request,
    response: Response,
    version_id: Identity | None = None,
):
    service = reads(request, response)
    token = owner_token(request)
    dataset = selection(service, token, dataset_id, version_id)
    selected = dataset.active_version.id
    with service.expensive():
        payload = make_bundle(workflow(service.store, token, dataset_id, selected))
        service.store.retained_metadata(token, dataset_id, selected)
        return download(payload, dataset, "zip", "-workflow")
