from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field, JsonValue

from app.ingestion.schemas import Column, Dataset, DatasetSummary, Version
from app.ingestion.validation import ImportErrorResponse

from .files import StorageFiles
from .snapshots import (
    Snapshot,
    SnapshotColumn,
    SnapshotRow,
    encode_snapshot,
    new_id,
    read_cell,
    read_snapshot,
)


class Manifest(BaseModel):
    id: str
    summary: DatasetSummary
    original_id: str
    active_id: str
    versions: list[Version]
    revision: int = 0
    last_number: int = 0

    @property
    def cursor(self) -> int:
        return next(
            i for i, version in enumerate(self.versions) if version.id == self.active_id
        )

    @property
    def redo(self) -> list[Version]:
        return self.versions[self.cursor + 1 :]

    def version(self, version_id: str) -> Version:
        for version in self.versions:
            if version.id == version_id:
                return version
        raise ImportErrorResponse(
            404, "VERSION_NOT_FOUND", "This dataset version is unavailable."
        )

    def public(self, expires_at: datetime) -> Dataset:
        return Dataset(
            **self.summary.model_dump(),
            id=self.id,
            initial_version_id=self.original_id,
            expires_at=expires_at,
            original_version=self.version(self.original_id),
            active_version=self.version(self.active_id),
            history_revision=self.revision,
            can_undo=self.cursor > 0,
            can_redo=bool(self.redo),
        )


class DatasetVersions:
    def __init__(self, files: StorageFiles):
        self.files = files

    def write_candidate(
        self,
        owner_id: str,
        dataset_path: Path,
        version: Version,
        columns: tuple[SnapshotColumn, ...],
        rows: Iterable[SnapshotRow],
        operation: str,
        parameters: dict[str, JsonValue],
    ) -> Path:
        path = dataset_path / "versions" / version.id
        path.mkdir(parents=True)
        try:
            self.files.write(
                owner_id,
                path / "snapshot.jsonl",
                encode_snapshot(columns, rows),
                maximum=self.files.limits.snapshot,
            )
            record = VersionRecord(
                version=version, operation=operation, parameters=parameters
            )
            self.files.write(
                owner_id, path / "version.json", (record.model_dump_json().encode(),)
            )
        except BaseException:
            self.files.remove(path)
            raise
        return path

    def initial(
        self,
        owner_id: str,
        path: Path,
        summary: DatasetSummary,
        columns: tuple[SnapshotColumn, ...],
        rows: Iterable[SnapshotRow],
        now: datetime,
    ) -> Version:
        version = Version(
            id=new_id(),
            number="V01",
            parent_version_id=None,
            created_at=now,
            row_count=summary.row_count,
            column_count=summary.column_count,
        )
        self.write_candidate(
            owner_id,
            path,
            version,
            columns,
            rows,
            "import",
            summary.options.model_dump(),
        )
        return version

    def commit_initial(
        self, owner_id: str, path: Path, summary: DatasetSummary, version: Version
    ) -> Manifest:
        manifest = Manifest(
            id=new_id(),
            summary=summary,
            original_id=version.id,
            active_id=version.id,
            versions=[version],
        )
        self.publish(owner_id, path, manifest)
        return manifest

    def manifest(self, path: Path) -> Manifest:
        return Manifest.model_validate_json((path / "dataset.json").read_bytes())

    def publish(self, owner_id: str, path: Path, manifest: Manifest) -> None:
        self.files.publish(
            owner_id, path / "dataset.json", manifest.model_dump_json().encode()
        )

    def size(self, path: Path, version: Version) -> int:
        return (path / "versions" / version.id / "snapshot.jsonl").stat().st_size

    def read(
        self, path: Path, version: Version, *, start: int = 0, limit: int | None = None
    ) -> Snapshot:
        return read_snapshot(
            path / "versions" / version.id / "snapshot.jsonl", start=start, limit=limit
        )

    def cell(
        self, path: Path, version: Version, row_id: str, column_id: str
    ) -> tuple[bool, bool, object]:
        return read_cell(
            path / "versions" / version.id / "snapshot.jsonl", row_id, column_id
        )

    def next_version(
        self,
        manifest: Manifest,
        base_id: str,
        rows: int,
        columns: int,
        now: datetime,
        column_schema: list[Column] | None = None,
    ) -> Version:
        if base_id != manifest.active_id:
            raise ImportErrorResponse(
                409, "STALE_VERSION", "The active dataset version changed."
            )
        if manifest.cursor + 1 >= self.files.limits.versions:
            raise ImportErrorResponse(
                413,
                "VERSION_LIMIT",
                "The dataset has reached its retained version limit.",
                max_versions=self.files.limits.versions,
            )
        self.files.limits.shape(rows, columns)
        return Version(
            id=new_id(),
            number=f"V{max(manifest.last_number, int(manifest.versions[-1].number[1:])) + 1:02}",
            parent_version_id=base_id,
            created_at=now,
            row_count=rows,
            column_count=columns,
            column_schema=column_schema,
        )

    def advance(
        self, owner_id: str, path: Path, manifest: Manifest, version: Version
    ) -> Manifest:
        updated = manifest.model_copy(
            update={
                "active_id": version.id,
                "versions": [*manifest.versions[: manifest.cursor + 1], version],
                "last_number": int(version.number[1:]),
                "revision": manifest.revision + 1,
            }
        )
        self.publish(owner_id, path, updated)
        for abandoned in manifest.redo:
            self.files.remove(path / "versions" / abandoned.id)
        return updated

    def commit_reviewed(
        self,
        owner_id: str,
        path: Path,
        manifest: Manifest,
        reviewed: Path,
        record: VersionRecord,
    ) -> Manifest:
        directory = path / "versions" / record.version.id
        directory.mkdir()
        snapshot = directory / "snapshot.jsonl"
        moved = False
        try:
            self.files.write(
                owner_id,
                directory / "version.json",
                (record.model_dump_json().encode(),),
            )
            self.files.move(reviewed, snapshot)
            moved = True
            return self.advance(owner_id, path, manifest, record.version)
        except BaseException:
            try:
                if moved:
                    self.files.move(snapshot, reviewed)
            finally:
                self.files.remove(directory)
            raise

    def create(
        self,
        owner_id: str,
        path: Path,
        manifest: Manifest,
        base_id: str,
        snapshot: Snapshot,
        operation: str,
        parameters: dict[str, JsonValue],
        now: datetime,
    ) -> Version:
        if manifest.redo:
            raise ImportErrorResponse(
                409,
                "REDO_APPROVAL_REQUIRED",
                "Review the redo branch before publishing.",
            )
        version = self.next_version(
            manifest, base_id, len(snapshot.rows), len(snapshot.columns), now
        )
        candidate = self.write_candidate(
            owner_id,
            path,
            version,
            snapshot.columns,
            snapshot.rows,
            operation,
            parameters,
        )
        try:
            self.advance(owner_id, path, manifest, version)
        except BaseException:
            self.files.remove(candidate)
            raise
        return version


class OperationHistory(BaseModel):
    impact: list[dict[str, JsonValue]] | None = None
    name: str
    category: str
    schema_version: int
    dataset_id: str
    input_version_id: str
    output_version_id: str
    targets: list[dict[str, JsonValue]]
    changes: dict[str, JsonValue]
    warnings: list[str]
    summary: dict[str, JsonValue] = Field(default_factory=dict)
    applied_at: datetime


class VersionRecord(BaseModel):
    version: Version
    operation: str
    parameters: dict[str, JsonValue]
    transformation: OperationHistory | None = None
