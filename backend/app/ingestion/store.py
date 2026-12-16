"""Coordinate ingestion with the process-local anonymous workspace and disk storage."""

from __future__ import annotations

import secrets
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import JsonValue

from app.storage.files import StorageFiles, exclusive_root
from app.storage.snapshots import Snapshot, from_frame, json_line, new_id
from app.storage.versions import DatasetVersions, Manifest

from .inference import infer, preview_cell
from .parsers import parse
from .schemas import (
    ActiveDataset,
    ConfirmImport,
    Dataset,
    DatasetSummary,
    ImportOptions,
    Preview,
    SessionInfo,
    Version,
)
from .validation import ImportErrorResponse, Limits, source_identity

if TYPE_CHECKING:
    from app.transformations.candidates import Candidate

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(UTC)


@contextmanager
def isolated_store(root: Path, clock: Clock = utc_now) -> Iterator[ImportStore]:
    with exclusive_root(root):
        store = ImportStore(root, Limits(), clock)
        try:
            yield store
        finally:
            store.close()


@dataclass
class Stage:
    path: Path
    preview: Preview
    base: tuple[str, str, int] | None
    version: Version | None


@dataclass
class Confirmed:
    path: Path
    id: str
    request: ConfirmImport | None
    name: str | None = None


@dataclass
class Owner:
    id: str
    path: Path
    created: datetime
    last_activity: datetime
    absolute: datetime
    stage: Stage | None = None
    datasets: dict[str, Confirmed] = field(default_factory=dict)
    active: Confirmed | None = None
    transformation: Candidate | None = None
    last_transformation: tuple[str, str] | None = None
    transformation_busy: bool = False
    writers: int = 0
    sql_history: list[str] = field(default_factory=list)
    ended: bool = False


def unavailable() -> ImportErrorResponse:
    return ImportErrorResponse(
        404,
        "IMPORT_NOT_FOUND",
        "This import is unavailable or expired. Start a new preview.",
    )


class ImportStore:
    def __init__(self, root: Path, limits: Limits, clock: Clock = utc_now):
        self.root = root
        self.limits = limits
        self.clock = clock
        self.idle = timedelta(seconds=limits.idle_seconds)
        self.preview_ttl = timedelta(seconds=limits.preview_seconds)
        self.files = StorageFiles(root, limits)
        self.versions = DatasetVersions(self.files)
        # One lock covers publication, ownership checks, reads, cleanup and quota accounting.
        self.lock = self.files.lock
        self.owners: dict[str, Owner] = {}
        self.on_dataset_removed: Callable[[str], None] | None = None

    def expires(self, owner: Owner) -> datetime:
        return min(owner.last_activity + self.idle, owner.absolute)

    def invalidate(self, token: str) -> None:
        owner = self.owners.pop(token)
        owner.ended = True
        if self.on_dataset_removed:
            for dataset_id in owner.datasets:
                self.on_dataset_removed(dataset_id)
        if not owner.writers:
            self.files.remove(owner.path)

    def clear_transformation(self, owner: Owner, reason: str) -> None:
        candidate = owner.transformation
        if candidate is not None:
            owner.transformation = None
            owner.last_transformation = (candidate.preview.preview_id, reason)
            if candidate.path is not None:
                self.files.remove(candidate.path)

    def version_published(self, owner: Owner, dataset_id: str) -> None:
        owner.last_activity = self.clock()
        self.clear_transformation(owner, "STALE_VERSION")
        if self.on_dataset_removed:
            self.on_dataset_removed(dataset_id)

    def sweep(self) -> None:
        with self.lock:
            now = self.clock()
            self.files.retry_cleanup()
            for token, owner in list(self.owners.items()):
                if self.expires(owner) <= now:
                    self.invalidate(token)
                    continue
                if (
                    owner.transformation
                    and owner.transformation.preview.expires_at <= now
                ):
                    self.clear_transformation(owner, "PREVIEW_EXPIRED")
                if owner.stage and owner.stage.preview.expires_at <= now:
                    expired = owner.stage
                    owner.stage = None
                    self.files.remove(expired.path)

    def close(self) -> None:
        with self.lock:
            for token in list(self.owners):
                self.invalidate(token)
            self.files.retry_cleanup()

    def session(self, token: str | None) -> str:
        with self.lock:
            self.sweep()
            if token and token in self.owners:
                self.owners[token].last_activity = self.clock()
                return token
            if len(self.owners) >= self.limits.clients:
                raise ImportErrorResponse(
                    429,
                    "SESSION_LIMIT",
                    "Temporary workspace capacity is full. Try again later.",
                    max_sessions=self.limits.clients,
                )
            token = secrets.token_urlsafe(32)
            owner_id = new_id()
            path = self.root / f"workspace-{owner_id}"
            now = self.clock()
            absolute = now + timedelta(seconds=self.limits.absolute_seconds)
            path.mkdir()
            try:
                self.files.write(
                    owner_id,
                    path / "session.json",
                    (
                        json_line(
                            {
                                "session_id": owner_id,
                                "created_at": now.isoformat(),
                                "absolute_expires_at": absolute.isoformat(),
                            }
                        ),
                    ),
                )
            except BaseException:
                self.files.remove(path)
                raise
            self.owners[token] = Owner(owner_id, path, now, now, absolute)
            return token

    def owned(self, token: str | None) -> Owner:
        owner = self.owners.get(token or "")
        if owner is None:
            if token:
                raise ImportErrorResponse(
                    401,
                    "SESSION_EXPIRED",
                    "This temporary workspace expired or the server restarted. Start a new import.",
                )
            raise ImportErrorResponse(
                401,
                "SESSION_REQUIRED",
                "Start an anonymous workspace before importing.",
            )
        return owner

    def current(self, token: str | None) -> ActiveDataset:
        with self.lock:
            self.sweep()
            owner = self.owners.get(token or "")
            if owner is None:
                return ActiveDataset(
                    dataset=None, status="expired" if token else "none"
                )
            dataset = (
                self.versions.manifest(owner.active.path).public(self.expires(owner))
                if owner.active
                else None
            )
            if dataset and owner.active:
                dataset.display_name = owner.active.name
            return ActiveDataset(
                dataset=dataset,
                status="active",
                session=SessionInfo(
                    created_at=owner.created,
                    last_activity_at=owner.last_activity,
                    idle_expires_at=owner.last_activity + self.idle,
                    absolute_expires_at=owner.absolute,
                ),
            )

    def end(self, token: str | None) -> None:
        with self.lock:
            self.sweep()
            if token and token in self.owners:
                self.invalidate(token)

    def active_stamp(self, owner: Owner) -> tuple[str, str, int] | None:
        if owner.active is None:
            return None
        manifest = self.versions.manifest(owner.active.path)
        return manifest.id, manifest.active_id, manifest.revision

    def pending_capacity(self, owner: Owner, *, transformation: bool = False) -> None:
        existing = owner.transformation if transformation else owner.stage
        if (
            existing is None
            and sum(
                int(candidate.stage is not None)
                + int(candidate.transformation is not None)
                for candidate in self.owners.values()
            )
            >= self.limits.pending
        ):
            raise ImportErrorResponse(
                429,
                "PREVIEW_LIMIT",
                "Refyn has reached its pending preview limit. Try again later.",
                max_previews=self.limits.pending,
            )

    def stage(
        self,
        token: str | None,
        filename: str,
        raw: bytes,
        options: ImportOptions,
        *,
        previous: Preview | None = None,
    ) -> Preview:
        filename, format = source_identity(filename, len(raw), self.limits)
        with self.lock:
            self.sweep()
            owner = self.owned(token)
            self.pending_capacity(owner)
            base = self.active_stamp(owner)
            prior_revision = owner.stage.preview.revision if owner.stage else None
            if previous and previous.revision != prior_revision:
                raise unavailable()
            directory = owner.path / f"import-{new_id()}"
            directory.mkdir()
            owner.writers += 1
        saved = False
        try:
            source = directory / "source"
            self.files.write(owner.id, source, (raw,))
            parsed = parse(source, format, options, self.limits)
            summary = version = None
            rows = []
            if parsed.frame is not None:
                columns, inference_warnings = infer(parsed.frame)
                warnings = parsed.warnings + inference_warnings
                subset = parsed.frame.head(self.limits.preview_rows)
                for row in subset.itertuples(index=False, name=None):
                    rows.append([preview_cell(value) for value in row])
                if any(
                    isinstance(value, str) and len(value) > 512
                    for row in subset.itertuples(index=False, name=None)
                    for value in row
                ):
                    warnings.append(
                        "Long values are shortened in the preview. Full values are preserved."
                    )
                summary = DatasetSummary(
                    filename=filename,
                    format=format,
                    size_bytes=len(raw),
                    row_count=len(parsed.frame),
                    column_count=len(columns),
                    columns=columns,
                    options=parsed.options,
                    warnings=warnings,
                )
                identities, records = from_frame(parsed.frame)
                version = self.versions.initial(
                    owner.id, directory, summary, identities, records, self.clock()
                )
            with self.lock:
                self.sweep()
                self.owned(token)
                current_base = self.active_stamp(owner)
                current_revision = owner.stage.preview.revision if owner.stage else None
                if current_base != base or current_revision != prior_revision:
                    raise ImportErrorResponse(
                        409,
                        "STALE_IMPORT",
                        "The workspace changed. Start a new preview.",
                    )
                self.pending_capacity(owner)
                now = self.clock()
                preview = Preview(
                    staged_import_id=previous.staged_import_id
                    if previous
                    else new_id(),
                    revision=new_id(),
                    expires_at=min(
                        now + self.preview_ttl, now + self.idle, owner.absolute
                    ),
                    filename=filename,
                    format=format,
                    sheets=parsed.sheets,
                    options=parsed.options,
                    dataset=summary,
                    rows=rows,
                    replacing=base is not None,
                    replacing_name=(
                        owner.active.name
                        or self.versions.manifest(owner.active.path).summary.filename
                    )
                    if owner.active
                    else None,
                )
                prior = owner.stage
                owner.stage = Stage(directory, preview, base, version)
                owner.last_activity = now
                saved = True
                if prior:
                    self.files.remove(prior.path)
                return preview
        finally:
            with self.lock:
                owner.writers -= 1
                if not saved:
                    self.files.remove(directory)
                if owner.ended and not owner.writers:
                    self.files.remove(owner.path)

    def stage_for(self, owner: Owner, staged_id: str) -> Stage:
        if not owner.stage or owner.stage.preview.staged_import_id != staged_id:
            raise unavailable()
        return owner.stage

    def configure(
        self, token: str | None, staged_id: str, options: ImportOptions
    ) -> Preview:
        with self.lock:
            self.sweep()
            stage = self.stage_for(self.owned(token), staged_id)
            raw = (stage.path / "source").read_bytes()
        return self.stage(
            token, stage.preview.filename, raw, options, previous=stage.preview
        )

    def cancel(self, token: str | None, staged_id: str) -> None:
        with self.lock:
            self.sweep()
            owner = self.owned(token)
            stage = self.stage_for(owner, staged_id)
            owner.stage = None
            owner.last_activity = self.clock()
            self.files.remove(stage.path)

    def confirm(self, token: str | None, request: ConfirmImport) -> Dataset:
        with self.lock:
            self.sweep()
            owner = self.owned(token)
            if owner.active and owner.active.request == request:
                return self.versions.manifest(owner.active.path).public(
                    self.expires(owner)
                )
            stage = self.stage_for(owner, request.staged_import_id)
            summary = stage.preview.dataset
            if (
                stage.preview.revision != request.revision
                or summary is None
                or stage.version is None
            ):
                raise ImportErrorResponse(
                    409,
                    "STALE_IMPORT",
                    "Review the current parsed preview before confirming.",
                )
            prior = owner.active
            if stage.base != self.active_stamp(owner):
                raise ImportErrorResponse(
                    409, "STALE_IMPORT", "The workspace changed. Start a new preview."
                )
            if request.add and request.replace:
                raise ImportErrorResponse(422, "IMPORT_MODE", "Choose add or replace.")
            if request.add:
                self.check_capacity(owner)
                prior = None
            if prior and not request.replace:
                raise ImportErrorResponse(
                    409,
                    "REPLACEMENT_REQUIRED",
                    "Confirm replacement of the active dataset.",
                )
            manifest = self.versions.commit_initial(
                owner.id, stage.path, summary, stage.version
            )
            owner.active = Confirmed(stage.path, manifest.id, request)
            owner.datasets[manifest.id] = owner.active
            self.clear_transformation(owner, "PREVIEW_REPLACED")
            owner.stage = None
            owner.last_activity = self.clock()
            if prior:
                del owner.datasets[prior.id]
                owner.last_transformation = None
                if self.on_dataset_removed:
                    self.on_dataset_removed(prior.id)
                self.files.remove(prior.path)
            return manifest.public(self.expires(owner))

    def check_capacity(self, owner: Owner) -> None:
        if len(owner.datasets) >= 8:
            raise ImportErrorResponse(
                413,
                "DATASET_LIMIT",
                "Remove a dataset first. A workspace holds up to eight datasets.",
            )

    def owned_dataset(
        self, token: str | None, dataset_id: str
    ) -> tuple[Owner, Confirmed, Manifest]:
        self.sweep()
        owner = self.owned(token)
        if not owner.active or owner.active.id != dataset_id:
            raise ImportErrorResponse(
                404, "DATASET_NOT_FOUND", "This dataset is unavailable."
            )
        return owner, owner.active, self.versions.manifest(owner.active.path)

    def dataset_metadata(self, token: str | None, dataset_id: str) -> Dataset:
        with self.lock:
            owner, _, manifest = self.owned_dataset(token, dataset_id)
            return manifest.public(self.expires(owner))

    def active_metadata(
        self, token: str | None, dataset_id: str, version_id: str
    ) -> Dataset:
        with self.lock:
            owner, _, manifest = self.owned_dataset(token, dataset_id)
            if manifest.active_id != version_id:
                raise ImportErrorResponse(
                    409,
                    "STALE_VERSION",
                    "The active version changed. Reload the workspace.",
                )
            return manifest.public(self.expires(owner))

    def retained_metadata(
        self, token: str | None, dataset_id: str, version_id: str
    ) -> Dataset:
        with self.lock:
            owner, _, manifest = self.owned_dataset(token, dataset_id)
            version = manifest.version(version_id)
            return manifest.public(self.expires(owner)).model_copy(
                update={"active_version": version}
            )

    def read_active(
        self,
        token: str | None,
        dataset_id: str,
        version_id: str,
        *,
        start: int = 0,
        limit: int | None = None,
        historical: bool = False,
    ) -> tuple[Dataset, Snapshot, int]:
        with self.lock:
            owner, active, manifest = self.owned_dataset(token, dataset_id)
            if not historical and manifest.active_id != version_id:
                raise ImportErrorResponse(
                    409,
                    "STALE_VERSION",
                    "The active version changed. Reload the workspace.",
                )
            version = manifest.version(version_id)
            snapshot = self.versions.read(
                active.path, version, start=start, limit=limit
            )
            return (
                manifest.public(self.expires(owner)).model_copy(
                    update={"active_version": version}
                ),
                snapshot,
                self.versions.size(active.path, version),
            )

    def read_active_cell(
        self,
        token: str | None,
        dataset_id: str,
        version_id: str,
        row_id: str,
        column_id: str,
    ) -> object:
        with self.lock:
            _, active, manifest = self.owned_dataset(token, dataset_id)
            if manifest.active_id != version_id:
                raise ImportErrorResponse(
                    409,
                    "STALE_VERSION",
                    "The active version changed. Reload the workspace.",
                )
            column, row, value = self.versions.cell(
                active.path, manifest.version(version_id), row_id, column_id
            )
            if not column:
                raise ImportErrorResponse(
                    404, "COLUMN_NOT_FOUND", "This column is unavailable."
                )
            if not row:
                raise ImportErrorResponse(
                    404, "ROW_NOT_FOUND", "This row is unavailable."
                )
            return value

    def read_version(
        self, token: str | None, dataset_id: str, version_id: str | None = None
    ) -> Snapshot:
        """Read a named version (or the active version) while protecting its files from cleanup."""
        with self.lock:
            _, active, manifest = self.owned_dataset(token, dataset_id)
            return self.versions.read(
                active.path,
                manifest.version(
                    version_id if version_id is not None else manifest.active_id
                ),
            )

    def create_version(
        self,
        token: str | None,
        dataset_id: str,
        base_id: str,
        snapshot: Snapshot,
        *,
        operation: str,
        parameters: dict[str, JsonValue],
    ) -> Version:
        with self.lock:
            owner, active, manifest = self.owned_dataset(token, dataset_id)
            version = self.versions.create(
                owner.id,
                active.path,
                manifest,
                base_id,
                snapshot,
                operation,
                parameters,
                self.clock(),
            )
            self.version_published(owner, dataset_id)
            return version
