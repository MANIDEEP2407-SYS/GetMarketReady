"""Object storage. The local driver is for single-host use; S3 arrives in Milestone 9."""

import hashlib
import os
import re
import time
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Protocol

from vibe_audit.core.settings import get_settings

_KEY = re.compile(r"[a-z0-9-]+(/[a-z0-9-]+)*")


@dataclass(frozen=True)
class StoredObject:
    key: str
    sha256: str
    size: int


class ObjectStore(Protocol):
    def put(self, key: str, data: BinaryIO) -> StoredObject: ...
    def delete(self, key: str) -> None: ...
    def open(self, key: str) -> BinaryIO: ...
    def prune(self, prefix: str, max_age_seconds: float) -> int: ...


class LocalObjectStore:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        # Keys are built from server-generated IDs, never from user-supplied names.
        if not _KEY.fullmatch(key):
            raise ValueError("invalid storage key")
        return self.root / key

    def put(self, key: str, data: BinaryIO) -> StoredObject:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Unique per call: two workers may store the same key at once.
        partial = path.with_name(f"{path.name}.{uuid.uuid4().hex}.partial")
        hasher, size = hashlib.sha256(), 0
        try:
            with partial.open("wb") as out:
                while chunk := data.read(1024 * 1024):
                    hasher.update(chunk)
                    size += len(chunk)
                    out.write(chunk)
            os.replace(partial, path)
        finally:
            partial.unlink(missing_ok=True)
        return StoredObject(key, hasher.hexdigest(), size)

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def open(self, key: str) -> BinaryIO:
        """Raises FileNotFoundError if the object was deleted."""
        return self._path(key).open("rb")

    def prune(self, prefix: str, max_age_seconds: float) -> int:
        """Delete objects under prefix that were stored longer ago than max_age_seconds."""
        folder = self._path(prefix)
        if not folder.is_dir():
            return 0
        cutoff, removed = time.time() - max_age_seconds, 0
        for path in folder.rglob("*"):
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue  # in use or already gone; the next prune tries again
        return removed


@lru_cache
def get_object_store() -> ObjectStore:
    return LocalObjectStore(get_settings().storage_root)
