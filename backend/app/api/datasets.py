from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.api.imports import (
    import_store,
    owner_token,
    parse_slot,
    read_json,
    require_mutation,
)
from app.ingestion.schemas import DatasetSummary, ImportOptions, Version
from app.ingestion.store import Confirmed
from app.ingestion.validation import ImportErrorResponse
from app.relations import Relation, plan
from app.storage.snapshots import new_id
from app.storage.versions import Manifest, VersionRecord

router = APIRouter()


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["switch", "rename", "remove"]
    left: str
    left_version: str
    target: str
    name: str = Field(default="", max_length=80, pattern=r"^[^\x00-\x1f]*$")
    confirm: bool = False


def checked(store, token, spec):
    store.sweep()
    owner = store.owned(token)
    stamp = store.active_stamp(owner)
    if not stamp or stamp[:2] != (spec.left, spec.left_version):
        raise ImportErrorResponse(
            409, "STALE_VERSION", "Active dataset changed. Reload the workspace."
        )
    return owner


def columns(manifest):
    v = manifest.version(manifest.active_id)
    return v.column_schema or manifest.summary.columns


@router.get("/catalog")
def catalog(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    store = import_store(request)
    with store.lock:
        store.sweep()
        owner = store.owned(owner_token(request))
        result = []
        for item in owner.datasets.values():
            m = store.versions.manifest(item.path)
            result.append(
                {
                    "id": item.id,
                    "name": item.name or m.summary.filename,
                    "version": m.active_id,
                    "rows": m.version(m.active_id).row_count,
                    "columns": [c.name for c in columns(m)],
                }
            )
        return result


@router.post("/catalog", status_code=204)
async def manage(request: Request):
    require_mutation(request)
    spec = await read_json(request, Change)
    store = import_store(request)
    with store.lock:
        owner = checked(store, owner_token(request), spec)
        target = owner.datasets.get(spec.target)
        if not target or (spec.action != "switch" and target != owner.active):
            raise ImportErrorResponse(
                404, "DATASET_NOT_FOUND", "Select an available dataset."
            )
        if spec.action == "rename":
            if not spec.name.strip():
                raise ImportErrorResponse(422, "NAME", "Enter a dataset name.")
            target.name = spec.name.strip()
        else:
            if spec.action == "remove":
                if not spec.confirm:
                    raise ImportErrorResponse(409, "CONFIRM", "Confirm removal first.")
                del owner.datasets[target.id]
                if store.on_dataset_removed:
                    store.on_dataset_removed(target.id)
                store.files.remove(target.path)
                target = next(iter(owner.datasets.values()), None)
            owner.active = target
            store.clear_transformation(owner, "STALE_VERSION")
        owner.last_activity = store.clock()


def combine(store, token, spec):
    with parse_slot():
        with store.lock:
            owner = checked(store, token, spec)
            right = owner.datasets.get(spec.right)
            if not right or right == owner.active or not spec.name.strip():
                raise ImportErrorResponse(
                    422, "RELATION", "Choose two different datasets and a result name."
                )
            items = [owner.active, right]
            manifests = [store.versions.manifest(item.path) for item in items]
            if manifests[1].active_id != spec.right_version:
                raise ImportErrorResponse(
                    409, "STALE_VERSION", "The second dataset changed. Review again."
                )
            store.check_capacity(owner)
            limits = store.limits
            budget = min(
                limits.session_bytes - store.files.usage[owner.id],
                limits.storage_bytes - store.files.total,
            )
            snapshots = [
                store.versions.read(item.path, m.version(m.active_id))
                for item, m in zip(items, manifests, strict=True)
            ]
        report, schema, identities, records = plan(
            spec, snapshots, list(map(columns, manifests)), limits, budget
        )
        summary = DatasetSummary(
            filename=spec.name.strip(),
            format="json",
            size_bytes=report["bytes"],
            row_count=report["rows"],
            column_count=len(schema),
            columns=schema,
            options=ImportOptions(),
            warnings=["Derived snapshot. Recipes require the combined data as input."],
            lineage=spec.model_dump(exclude={"apply"}),
        )
        version = Version(
            id=new_id(),
            number="V01",
            parent_version_id=None,
            created_at=store.clock(),
            row_count=summary.row_count,
            column_count=summary.column_count,
        )
        manifest = Manifest(
            id=new_id(),
            summary=summary,
            original_id=version.id,
            active_id=version.id,
            versions=[version],
        )
        record = VersionRecord(
            version=version, operation="relation", parameters=summary.lineage
        )
        required = (
            summary.size_bytes
            + len(record.model_dump_json().encode())
            + len(manifest.model_dump_json().encode())
        )
        with store.lock:
            owner = checked(store, token, spec)
            if (
                owner.datasets.get(spec.right) != right
                or store.versions.manifest(right.path).active_id != spec.right_version
            ):
                raise ImportErrorResponse(
                    409, "STALE_VERSION", "The second dataset changed. Review again."
                )
            store.check_capacity(owner)
            if (
                required
                > min(
                    limits.session_bytes - store.files.usage[owner.id],
                    limits.storage_bytes - store.files.total,
                )
                and not report["issues"]
            ):
                report["issues"].append(
                    "Insufficient storage for the result and its metadata."
                )
            if not spec.apply:
                return report
            if report["issues"]:
                raise ImportErrorResponse(422, "RELATION", report["issues"][0])
            path = owner.path / f"derived-{new_id()}"
            path.mkdir()
            try:
                store.versions.write_candidate(
                    owner.id,
                    path,
                    version,
                    identities,
                    records,
                    record.operation,
                    record.parameters,
                )
                store.versions.publish(owner.id, path, manifest)
            except BaseException:
                store.files.remove(path)
                raise
            owner.active = Confirmed(path, manifest.id, None)
            owner.datasets[manifest.id] = owner.active
            owner.last_activity = store.clock()
            store.clear_transformation(owner, "STALE_VERSION")
            return manifest.public(store.expires(owner))


@router.post("/relations")
async def relations(request: Request, response: Response):
    require_mutation(request)
    response.headers["Cache-Control"] = "no-store"
    spec = await read_json(request, Relation, cap=16384)
    return await run_in_threadpool(
        combine, import_store(request), owner_token(request), spec
    )
