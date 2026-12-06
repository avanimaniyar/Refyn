from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path

from app.ingestion.schemas import Column
from app.storage.files import StorageFiles
from app.storage.snapshots import Snapshot, encode_snapshot

from .schemas import OperationTarget, TransformationPreview


@dataclass(frozen=True)
class Candidate:
    preview: TransformationPreview
    path: Path | None
    digest: str | None
    columns: list[Column]
    targets: list[OperationTarget]
    history_revision: int

    @property
    def snapshot(self) -> Path | None:
        return self.path / "snapshot.jsonl" if self.path is not None else None

    def verified_snapshot(self, files: StorageFiles, owner_id: str) -> Path | None:
        path = self.snapshot
        if path is None or self.digest is None:
            return None
        try:
            size = path.stat().st_size
            if size > files.limits.snapshot or files.files.get(path) != (
                owner_id,
                size,
            ):
                return None
            with path.open("rb") as stream:
                return (
                    path
                    if file_digest(stream, "sha256").hexdigest() == self.digest
                    else None
                )
        except OSError:
            return None


def write_candidate(
    files: StorageFiles, owner_id: str, path: Path, snapshot: Snapshot
) -> str:
    path.mkdir()
    digest = sha256()

    def blocks() -> Iterator[bytes]:
        for block in encode_snapshot(snapshot.columns, snapshot.rows):
            digest.update(block)
            yield block

    files.write(
        owner_id, path / "snapshot.jsonl", blocks(), maximum=files.limits.snapshot
    )
    return digest.hexdigest()
