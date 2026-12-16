from datetime import timedelta
from pathlib import Path

from app.analytics.diagnostics import impact
from app.exploration.service import DatasetReads, schema
from app.ingestion.schemas import Column
from app.ingestion.store import ImportStore, Owner
from app.ingestion.validation import ImportErrorResponse
from app.storage.snapshots import new_id
from app.storage.versions import OperationHistory, VersionRecord

from .candidates import Candidate, write_candidate
from .catalog import OPERATIONS
from .engine import execute
from .pipeline import PIPELINE, run
from .registry import operation_for
from .restore import RESTORE, restore
from .schemas import (
    Applied,
    Operations,
    PreviewAction,
    PreviewRequest,
    StructuralLimits,
    TransformationPreview,
)

TERMINAL_ERRORS = {
    "STALE_VERSION": "The active version changed. Generate a fresh preview.",
    "PREVIEW_EXPIRED": "The preview expired. Generate a fresh preview.",
    "PREVIEW_DISCARDED": "The preview was discarded. Generate a fresh preview.",
    "PREVIEW_CONSUMED": "This preview has already been applied.",
    "PREVIEW_REPLACED": "A newer preview replaced this one. Review the current preview.",
    "CANDIDATE_INVALID": "The reviewed candidate is unavailable. Generate a fresh preview.",
}


def pending(owner: Owner, preview_id: str) -> Candidate:
    if owner.transformation and owner.transformation.preview.preview_id == preview_id:
        return owner.transformation
    if owner.last_transformation and owner.last_transformation[0] == preview_id:
        reason = owner.last_transformation[1]
        if reason in TERMINAL_ERRORS:
            raise ImportErrorResponse(409, reason, TERMINAL_ERRORS[reason])
    raise ImportErrorResponse(
        404,
        "PREVIEW_NOT_FOUND",
        "This preview is unavailable. Generate a fresh preview.",
    )


def check_version(active_id: str, expected_id: str) -> None:
    if active_id != expected_id:
        raise ImportErrorResponse(
            409,
            "STALE_VERSION",
            "The active version changed. Generate a fresh preview.",
        )


def recorded(metrics):
    """Do not persist raw category values from the live statistical preview."""
    return [
        {
            "metric": m.get("ledger_metric", m["metric"]),
            "before": m["before"],
            "after": m["after"],
        }
        for m in metrics
    ]


def check_idle(owner: Owner) -> None:
    if owner.transformation_busy:
        raise ImportErrorResponse(
            409, "TRANSFORM_BUSY", "A transformation preview is being generated."
        )


class Transformations:
    def __init__(self, store: ImportStore, reads: DatasetReads):
        self.store = store
        self.reads = reads
        self.ttl = timedelta(seconds=store.limits.transform_preview_seconds)

    def operations(
        self, token: str | None, dataset_id: str, version_id: str
    ) -> Operations:
        active = self.store.active_metadata(token, dataset_id, version_id)
        short_read = (
            active.initial_version_id == version_id
            or active.active_version.column_schema is not None
        )
        with self.reads.expensive(profile=not short_read):
            dataset, snapshot, _ = self.store.read_active(
                token, dataset_id, version_id, limit=0 if short_read else None
            )
            columns = schema(dataset, snapshot)
            self.store.active_metadata(token, dataset_id, version_id)
        return Operations(
            dataset_id=dataset_id,
            version_id=version_id,
            operations=[operation.info for operation in OPERATIONS.values()],
            columns=columns,
            limits=StructuralLimits(
                filter_conditions=self.store.limits.transform_filter_conditions,
                sort_keys=self.store.limits.transform_sort_keys,
            ),
        )

    def current(
        self, token: str | None, dataset_id: str, version_id: str
    ) -> TransformationPreview | None:
        with self.store.lock:
            owner, _, manifest = self.store.owned_dataset(token, dataset_id)
            check_version(manifest.active_id, version_id)
            return owner.transformation.preview if owner.transformation else None

    def preview(
        self, token: str | None, request: PreviewRequest
    ) -> TransformationPreview:
        with self.store.lock:
            owner, _, manifest = self.store.owned_dataset(token, request.dataset_id)
            check_version(manifest.active_id, request.version_id)
            check_idle(owner)
            if request.operation not in (RESTORE.id, PIPELINE.id):
                operation_for(request.operation)
            self.store.pending_capacity(owner, transformation=True)
            owner.transformation_busy = True
            owner.writers += 1
        preview_id = new_id()
        directory: Path | None = None
        saved = False
        try:
            with self.reads.expensive(profile=True):
                dataset, base, _ = self.store.read_active(
                    token, request.dataset_id, request.version_id
                )
                columns = schema(dataset, base)
                if request.operation in (RESTORE.id, PIPELINE.id):
                    original, snapshot, _ = self.store.read_active(
                        token,
                        request.dataset_id,
                        dataset.initial_version_id,
                        historical=True,
                    )
                    if request.operation == PIPELINE.id:
                        draft = run(
                            request,
                            base,
                            columns,
                            snapshot,
                            schema(original, snapshot),
                            self.store.limits,
                            lambda snap, cols, d: recorded(
                                impact(dataset, snap, cols, d)
                            ),
                        )
                    else:
                        draft = restore(
                            request.parameters,
                            base,
                            columns,
                            snapshot,
                            schema(original, snapshot),
                            dataset.initial_version_id,
                        )
                    self.store.limits.shape(len(snapshot.rows), len(snapshot.columns))
                else:
                    draft = execute(request, base, columns, self.store.limits)
                measured = impact(dataset, base, columns, draft)
                digest = None
                if draft.has_changes:
                    directory = owner.path / f"candidate-{preview_id}"
                    try:
                        digest = write_candidate(
                            self.store.files,
                            owner.id,
                            directory,
                            draft.execution.snapshot,
                        )
                    except ValueError as exc:
                        raise ImportErrorResponse(
                            500,
                            "EXECUTION_FAILED",
                            "The operation returned invalid stored values.",
                        ) from exc
            with self.store.lock:
                _, _, manifest = self.store.owned_dataset(token, request.dataset_id)
                check_version(manifest.active_id, request.version_id)
                self.store.pending_capacity(owner, transformation=True)
                now = self.store.clock()
                redo_count = len(manifest.redo)
                branch_warning = (
                    [
                        f"Applying this operation removes {redo_count} redoable version(s)."
                    ]
                    if redo_count
                    else []
                )
                preview = TransformationPreview(
                    impact=measured,
                    preview_id=preview_id,
                    dataset_id=request.dataset_id,
                    base_version=dataset.active_version,
                    operation=draft.operation,
                    parameters=draft.parameters,
                    candidate=draft.changes.after,
                    changes=draft.changes,
                    examples=draft.examples,
                    warnings=[
                        *draft.operation.warnings,
                        *draft.execution.warnings,
                        *branch_warning,
                    ],
                    redo_versions=redo_count,
                    created_at=now,
                    expires_at=min(
                        now + self.ttl, now + self.store.idle, owner.absolute
                    ),
                    has_changes=draft.has_changes,
                    summary=draft.execution.summary,
                )
                columns = [
                    Column.model_validate(column.model_dump())
                    for column in draft.execution.columns
                ]
                self.store.clear_transformation(owner, "PREVIEW_REPLACED")
                owner.transformation = Candidate(
                    preview,
                    directory,
                    digest,
                    columns,
                    draft.execution.targets,
                    manifest.revision,
                )
                owner.last_activity = now
                saved = True
                return preview
        finally:
            with self.store.lock:
                owner.writers -= 1
                owner.transformation_busy = False
                if directory is not None and not saved:
                    self.store.files.remove(directory)
                if owner.ended and not owner.writers:
                    self.store.files.remove(owner.path)

    def apply(self, token: str | None, request: PreviewAction) -> Applied:
        with self.store.lock:
            owner, active, manifest = self.store.owned_dataset(
                token, request.dataset_id
            )
            check_idle(owner)
            if owner.last_transformation == (request.preview_id, "PREVIEW_CONSUMED"):
                pending(owner, request.preview_id)
            check_version(manifest.active_id, request.version_id)
            candidate = pending(owner, request.preview_id)
            preview = candidate.preview
            check_version(preview.base_version.id, request.version_id)
            if not preview.has_changes:
                raise ImportErrorResponse(
                    409, "NO_CHANGES", "This preview contains no changes."
                )
            if candidate.history_revision != manifest.revision:
                raise ImportErrorResponse(
                    409, "STALE_HISTORY", "History changed. Review a fresh preview."
                )
            if preview.redo_versions and not request.approve_redo_discard:
                raise ImportErrorResponse(
                    409,
                    "REDO_APPROVAL_REQUIRED",
                    "Confirm removal of the redo branch before applying.",
                    redo_versions=preview.redo_versions,
                )
            reviewed = candidate.verified_snapshot(self.store.files, owner.id)
            if reviewed is None:
                self.store.clear_transformation(owner, "CANDIDATE_INVALID")
                raise ImportErrorResponse(
                    409, "CANDIDATE_INVALID", TERMINAL_ERRORS["CANDIDATE_INVALID"]
                )
            now = self.store.clock()
            if now >= self.store.expires(owner) or now >= preview.expires_at:
                self.store.sweep()
                self.store.owned(token)
                pending(owner, request.preview_id)
            version = self.store.versions.next_version(
                manifest,
                request.version_id,
                preview.candidate.rows,
                preview.candidate.columns,
                now,
                candidate.columns,
            )
            record = VersionRecord(
                version=version,
                operation=preview.operation.id,
                parameters=preview.parameters,
                transformation=OperationHistory(
                    name=preview.operation.name,
                    category=preview.operation.category,
                    schema_version=preview.operation.schema_version,
                    dataset_id=request.dataset_id,
                    input_version_id=request.version_id,
                    output_version_id=version.id,
                    targets=[
                        target.model_dump(mode="json") for target in candidate.targets
                    ],
                    changes=preview.changes.model_dump(mode="json"),
                    impact=recorded(preview.impact),
                    summary=preview.summary,
                    warnings=preview.warnings,
                    applied_at=now,
                ),
            )
            updated = self.store.versions.commit_reviewed(
                owner.id, active.path, manifest, reviewed, record
            )
            self.store.clear_transformation(owner, "PREVIEW_CONSUMED")
            self.store.version_published(owner, request.dataset_id)
            return Applied(
                preview_id=request.preview_id,
                dataset=updated.public(self.store.expires(owner)),
            )

    def discard(self, token: str | None, request: PreviewAction) -> None:
        with self.store.lock:
            owner, _, manifest = self.store.owned_dataset(token, request.dataset_id)
            check_version(manifest.active_id, request.version_id)
            check_idle(owner)
            if owner.last_transformation == (request.preview_id, "PREVIEW_DISCARDED"):
                return
            candidate = pending(owner, request.preview_id)
            check_version(candidate.preview.base_version.id, request.version_id)
            self.store.clear_transformation(owner, "PREVIEW_DISCARDED")
            owner.last_activity = self.store.clock()
