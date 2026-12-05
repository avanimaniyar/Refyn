import json
import os
import secrets
import shutil
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock

from .inference import infer, preview_cell, snapshot_cell
from .parsers import MISSING_FIELD, parse
from .schemas import ConfirmImport, Dataset, DatasetSummary, ImportOptions, Preview
from .validation import ImportErrorResponse, Limits, source_identity

PREVIEW_TTL = timedelta(minutes=15)
DATASET_TTL = timedelta(hours=2)


@contextmanager
def isolated_store(root: Path):
    """Own the temporary area for one server process, including after an unclean exit."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("a+b") as marker:
        if os.name == "nt":
            import msvcrt

            marker.seek(0)
            msvcrt.locking(marker.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for child in root.glob("import-*"):
            if child.is_dir() and not child.is_symlink() and not child.is_junction():
                shutil.rmtree(child)
        store = ImportStore(root, Limits())
        try:
            yield store
        finally:
            store.close()


@dataclass
class Stage:
    path: Path
    preview: Preview
    base_id: str | None


@dataclass
class Confirmed:
    path: Path
    dataset: Dataset
    request: ConfirmImport


@dataclass
class Owner:
    expires: datetime
    stage: Stage | None = None
    active: Confirmed | None = None


def unavailable() -> ImportErrorResponse:
    return ImportErrorResponse(
        404,
        "IMPORT_NOT_FOUND",
        "This import is unavailable or expired. Start a new preview.",
    )


class ImportStore:
    def __init__(self, root: Path, limits: Limits):
        self.root = root
        self.limits = limits
        self.owners: dict[str, Owner] = {}
        self.lock = RLock()
        self.retired: set[Path] = set()

    def retire(self, path: Path) -> None:
        try:
            shutil.rmtree(path)
        except FileNotFoundError:
            pass
        except OSError:
            self.retired.add(path)

    def sweep(self) -> None:
        with self.lock:
            now = datetime.now(UTC)
            retired, self.retired = self.retired, set()
            for path in retired:
                self.retire(path)
            for token, owner in list(self.owners.items()):
                if owner.stage and owner.stage.preview.expires_at <= now:
                    self.retire(owner.stage.path)
                    owner.stage = None
                if owner.active and owner.active.dataset.expires_at <= now:
                    self.retire(owner.active.path)
                    owner.active = None
                if not owner.stage and not owner.active and owner.expires <= now:
                    del self.owners[token]

    def close(self) -> None:
        with self.lock:
            for owner in self.owners.values():
                for artifact in (owner.stage, owner.active):
                    if artifact:
                        self.retire(artifact.path)
            self.owners.clear()
            self.sweep()

    def session(self, token: str | None) -> str:
        with self.lock:
            self.sweep()
            if token and token in self.owners:
                return token
            if len(self.owners) >= self.limits.clients or self.retired:
                raise ImportErrorResponse(
                    429,
                    "IMPORT_BUSY",
                    "Temporary import capacity is full. Try again later.",
                )
            token = secrets.token_urlsafe(32)
            self.owners[token] = Owner(datetime.now(UTC) + PREVIEW_TTL)
            return token

    def owned(self, token: str | None) -> Owner:
        owner = self.owners.get(token or "")
        if owner is None:
            raise ImportErrorResponse(
                401,
                "SESSION_REQUIRED",
                "The import session expired. Start a new preview.",
            )
        return owner

    def active(self, token: str | None) -> Dataset | None:
        with self.lock:
            self.sweep()
            owner = self.owners.get(token or "")
            return owner.active.dataset if owner and owner.active else None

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
            if self.retired:
                raise ImportErrorResponse(
                    429,
                    "IMPORT_BUSY",
                    "Temporary import capacity is full. Try again later.",
                )
            base_id = owner.active.dataset.id if owner.active else None
        directory = self.root / f"import-{secrets.token_hex(16)}"
        directory.mkdir()
        saved = False
        try:
            source = directory / "source"
            source.write_bytes(raw)
            parsed = parse(source, format, options, self.limits)
            summary = None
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
                self.write_snapshot(directory / "initial.jsonl", parsed.frame)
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
            with self.lock:
                self.sweep()
                owner = self.owned(token)
                current_base = owner.active.dataset.id if owner.active else None
                if current_base != base_id or (
                    previous
                    and (
                        not owner.stage
                        or owner.stage.preview.revision != previous.revision
                    )
                ):
                    raise ImportErrorResponse(
                        409,
                        "STALE_IMPORT",
                        "The workspace changed. Start a new preview.",
                    )
                expires = datetime.now(UTC) + PREVIEW_TTL
                preview = Preview(
                    staged_import_id=previous.staged_import_id
                    if previous
                    else secrets.token_hex(16),
                    revision=secrets.token_hex(16),
                    expires_at=expires,
                    filename=filename,
                    format=format,
                    sheets=parsed.sheets,
                    options=parsed.options,
                    dataset=summary,
                    rows=rows,
                    replacing=base_id is not None,
                )
                prior = owner.stage
                owner.stage = Stage(directory, preview, base_id)
                owner.expires = expires
                saved = True
                if prior:
                    self.retire(prior.path)
                return preview
        finally:
            if not saved:
                with self.lock:
                    self.retire(directory)

    def write_snapshot(self, path: Path, frame) -> None:
        with path.open("wb") as stream:
            columns = json.dumps(frame.columns.tolist(), ensure_ascii=False).encode(
                "utf-8"
            )
            stream.write(columns + b"\n")
            for row in frame.itertuples(index=False, name=None):
                encoded = json.dumps(
                    [
                        {"type": "missing_field"}
                        if value is MISSING_FIELD
                        else snapshot_cell(value)
                        for value in row
                    ],
                    ensure_ascii=False,
                    allow_nan=False,
                ).encode("utf-8")
                if stream.tell() + len(encoded) + 1 > self.limits.snapshot:
                    raise ImportErrorResponse(
                        413,
                        "SNAPSHOT_LIMIT",
                        "The parsed dataset exceeds the temporary storage limit.",
                    )
                stream.write(encoded + b"\n")

    def configure(
        self, token: str | None, staged_id: str, options: ImportOptions
    ) -> Preview:
        with self.lock:
            self.sweep()
            owner = self.owners.get(token or "")
            stage = owner.stage if owner else None
            if not stage or stage.preview.staged_import_id != staged_id:
                raise unavailable()
            raw = (stage.path / "source").read_bytes()
        return self.stage(
            token, stage.preview.filename, raw, options, previous=stage.preview
        )

    def cancel(self, token: str | None, staged_id: str) -> None:
        with self.lock:
            self.sweep()
            owner = self.owners.get(token or "")
            if (
                not owner
                or not owner.stage
                or owner.stage.preview.staged_import_id != staged_id
            ):
                raise unavailable()
            stage = owner.stage
            owner.stage = None
            self.retire(stage.path)

    def confirm(self, token: str | None, request: ConfirmImport) -> Dataset:
        with self.lock:
            self.sweep()
            owner = self.owners.get(token or "")
            if not owner:
                raise unavailable()
            if owner.active and owner.active.request == request:
                return owner.active.dataset
            stage = owner.stage
            if not stage or stage.preview.staged_import_id != request.staged_import_id:
                raise unavailable()
            if (
                stage.preview.revision != request.revision
                or stage.preview.dataset is None
            ):
                raise ImportErrorResponse(
                    409,
                    "STALE_IMPORT",
                    "Review the current parsed preview before confirming.",
                )
            prior = owner.active
            if stage.base_id != (prior.dataset.id if prior else None):
                raise ImportErrorResponse(
                    409, "STALE_IMPORT", "The workspace changed. Start a new preview."
                )
            if prior and not request.replace:
                raise ImportErrorResponse(
                    409,
                    "REPLACEMENT_REQUIRED",
                    "Confirm replacement of the active dataset.",
                )
            dataset = Dataset(
                **stage.preview.dataset.model_dump(),
                id=secrets.token_hex(16),
                initial_version_id=secrets.token_hex(16),
                expires_at=datetime.now(UTC) + DATASET_TTL,
            )
            owner.active = Confirmed(stage.path, dataset, request)
            owner.stage = None
            owner.expires = dataset.expires_at
            if prior:
                self.retire(prior.path)
            return dataset
