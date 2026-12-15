"""Bounded read-only assessments, tied to an owned workspace revision."""

import hashlib
import json
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.analytics.drift import compare, invalid, role
from app.analytics.readiness import readiness
from app.api.exploration import reads
from app.api.imports import owner_token, read_json, require_mutation
from app.exploration.schemas import Identity
from app.ingestion.validation import ImportErrorResponse

router = APIRouter(prefix="/assessments")
MAX_CELLS = 500000
MAX_BYTES = 16 * 1024**2


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    dataset: Identity
    version: Identity


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    stamp: str = Field(min_length=64, max_length=64)
    left: Source


class Readiness(Config):
    task: Literal["classification", "regression"]
    target: int
    features: list[int] = Field(min_length=1, max_length=24)
    identifier: int | None = None
    temporal: int | None = None
    group: int | None = None


class Comparison(Config):
    right: Source
    pairs: list[list[int]] = Field(max_length=100)
    keys: list[int] = Field(default_factory=list, max_length=8)


def workspace(store, token):
    store.sweep()
    owner = store.owned(token)
    manifests = {k: store.versions.manifest(v.path) for k, v in owner.datasets.items()}
    active = owner.active.id if owner.active else None
    revisions = [
        (k, m.active_id, m.revision, owner.datasets[k].name)
        for k, m in manifests.items()
    ]
    stamp = hashlib.sha256(json.dumps([active, revisions]).encode()).hexdigest()
    return owner, manifests, active, stamp


def fields(m, v):
    return v.column_schema or m.summary.columns


def bounded(result):
    if (
        len(json.dumps(result, allow_nan=False, ensure_ascii=False).encode())
        > 2 * 1024**2
    ):
        raise ImportErrorResponse(
            413, "ASSESSMENT_LIMIT", "Report exceeds 2 MiB. Reduce the selection."
        )
    return result


@router.get("/catalog")
def catalog(request: Request, response: Response, stamp_only: bool = False):
    store = reads(request, response).store
    with store.lock:
        owner, manifests, active, stamp = workspace(store, owner_token(request))
        if stamp_only:
            return {"stamp": stamp}
        datasets = []
        for key, m in manifests.items():
            versions = [
                {
                    "id": v.id,
                    "number": v.number,
                    "rows": v.row_count,
                    "columns": [
                        {"name": c.name, "type": c.logical_type, "role": role(c)}
                        for c in fields(m, v)
                    ],
                }
                for v in m.versions
            ]
            datasets.append(
                {
                    "id": key,
                    "name": owner.datasets[key].name or m.summary.filename,
                    "current": m.active_id,
                    "versions": versions,
                }
            )
    return bounded({"stamp": stamp, "active": active, "datasets": datasets})


def assess(service, token, config):
    store = service.store
    ml = isinstance(config, Readiness)
    sources = [config.left] if ml else [config.left, config.right]
    with service.expensive(profile=True):
        with store.lock:
            owner, manifests, active, stamp = workspace(store, token)
            if any(s.dataset not in manifests for s in sources):
                raise ImportErrorResponse(
                    404, "DATASET_NOT_FOUND", "Dataset unavailable."
                )
            if stamp != config.stamp:
                raise ImportErrorResponse(
                    409, "STALE_VERSION", "Workspace changed. Reload the assessment."
                )
            if ml and (
                config.left.dataset != active
                or config.left.version != manifests[active].active_id
            ):
                invalid("Assess the active version.")
            if not ml and config.left.dataset == config.right.dataset:
                invalid("Choose two independent datasets.")
            inputs = []
            size = cells = 0
            for s in sources:
                m = manifests[s.dataset]
                v = m.version(s.version)
                path = owner.datasets[s.dataset].path
                size += store.versions.size(path, v)
                cells += v.row_count * v.column_count
                if cells > min(MAX_CELLS, store.limits.cells) or size > min(
                    MAX_BYTES, store.limits.snapshot
                ):
                    raise ImportErrorResponse(
                        413,
                        "ASSESSMENT_LIMIT",
                        "Selected snapshots exceed the combined analysis budget. Use smaller inputs.",
                    )
                inputs.append((store.versions.read(path, v), fields(m, v)))
        if ml:
            report = readiness(*inputs[0], config)
        else:
            report = compare(*inputs, config.pairs, config.keys)
    if ml:
        quality = service.quality(token, active, config.left.version).assessment
        report["quality_findings"] = len(quality.issues)
    with store.lock:
        if workspace(store, token)[3] != stamp:
            raise ImportErrorResponse(
                409, "STALE_VERSION", "Workspace changed. Reload the assessment."
            )
    return bounded({"configuration": config.model_dump(), "report": report})


async def submit(request, response, model):
    require_mutation(request)
    spec = await read_json(request, model)
    return await run_in_threadpool(
        assess, reads(request, response), owner_token(request), spec
    )


@router.post("/readiness")
async def ml_readiness(request: Request, response: Response):
    return await submit(request, response, Readiness)


@router.post("/compare")
async def comparison(request: Request, response: Response):
    return await submit(request, response, Comparison)
