"""Process-owned temporary directories, byte quotas, and atomic publication."""

import os
import re
import shutil
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

from app.ingestion.validation import ImportErrorResponse, Limits

from .snapshots import new_id

OWNED_DIRECTORY = re.compile(r"(?:workspace|import)-[0-9a-f]{32}")


@contextmanager
def exclusive_root(root: Path) -> Iterator[None]:
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("a+b") as marker:
        if os.name == "nt":
            import msvcrt

            marker.seek(0)
            msvcrt.locking(marker.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for child in root.iterdir():
            if (
                OWNED_DIRECTORY.fullmatch(child.name)
                and child.is_dir()
                and not child.is_symlink()
                and not child.is_junction()
            ):
                shutil.rmtree(child)
        yield


class StorageFiles:
    def __init__(self, root: Path, limits: Limits):
        self.root = root
        self.limits = limits
        self.lock = RLock()
        self.files: dict[Path, tuple[str, int]] = {}
        self.usage: dict[str, int] = {}
        self.total = 0
        self.retired: set[Path] = set()

    def reserve(self, owner_id: str, path: Path, size: int) -> None:
        with self.lock:
            used = self.usage.get(owner_id, 0)
            if used + size > self.limits.session_bytes:
                raise ImportErrorResponse(
                    413,
                    "SESSION_STORAGE_LIMIT",
                    "This workspace has reached its temporary storage limit.",
                    max_bytes=self.limits.session_bytes,
                )
            if self.total + size > self.limits.storage_bytes:
                raise ImportErrorResponse(
                    413,
                    "APP_STORAGE_LIMIT",
                    "Refyn has reached its temporary storage limit.",
                    max_bytes=self.limits.storage_bytes,
                )
            _, previous = self.files.get(path, (owner_id, 0))
            self.files[path] = owner_id, previous + size
            self.usage[owner_id] = used + size
            self.total += size

    def forget(self, path: Path) -> None:
        entry = self.files.pop(path, None)
        if entry is None:
            return
        owner_id, size = entry
        self.total -= size
        self.usage[owner_id] -= size
        if not self.usage[owner_id]:
            del self.usage[owner_id]

    def remove(self, path: Path) -> None:
        with self.lock:
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
            except OSError:
                self.retired.add(path)
                return
            self.retired.discard(path)
            for file in tuple(self.files):
                if file == path or path in file.parents:
                    self.forget(file)

    def retry_cleanup(self) -> None:
        with self.lock:
            for path in tuple(self.retired):
                self.remove(path)

    def write(
        self,
        owner_id: str,
        path: Path,
        blocks: Iterable[bytes],
        *,
        maximum: int | None = None,
    ) -> None:
        size = 0
        created = False
        try:
            with path.open("xb") as stream:
                created = True
                for block in blocks:
                    size += len(block)
                    if maximum is not None and size > maximum:
                        raise ImportErrorResponse(
                            413,
                            "SNAPSHOT_LIMIT",
                            "The parsed dataset exceeds the snapshot limit.",
                            max_bytes=maximum,
                        )
                    self.reserve(owner_id, path, len(block))
                    stream.write(block)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            if created:
                self.remove(path)
            raise

    def move(self, source: Path, destination: Path) -> None:
        """Move an accounted file inside the runtime without charging for a copy."""
        with self.lock:
            if (
                destination in self.files
                or destination.exists()
                or source not in self.files
            ):
                raise OSError("Storage file cannot be moved")
            source.rename(destination)
            self.files[destination] = self.files.pop(source)

    def publish(self, owner_id: str, path: Path, data: bytes) -> None:
        """A manifest becomes visible only when its complete staged replacement succeeds."""
        temp = path.with_name(f".write-{new_id()}")
        self.write(owner_id, temp, (data,))
        try:
            with self.lock:
                os.replace(temp, path)
                self.forget(path)
                self.files[path] = self.files.pop(temp)
        finally:
            self.remove(temp)
