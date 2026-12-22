"""Object storage: a local folder for one host, or an S3 bucket (storage/s3.py) for several.

With an encryption key configured, objects are encrypted before they reach either one
(storage/encrypted.py)."""

import hashlib
import os
import re
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO, Protocol

from vibe_audit.core.crypto import get_key_ring
from vibe_audit.core.settings import get_settings

_KEY = re.compile(r"[a-z0-9-]+(/[a-z0-9-]+)*")


def check_key(key: str) -> str:
    # Keys are built from server-generated IDs, never from user-supplied names.
    if not _KEY.fullmatch(key):
        raise ValueError("invalid storage key")
    return key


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
    def keys(self) -> Iterator[str]: ...


class LocalObjectStore:
    def __init__(self, root: Path):
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        return self.root / check_key(key)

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

    def keys(self) -> Iterator[str]:
        for path in self.root.rglob("*"):
            key = path.relative_to(self.root).as_posix()
            if path.is_file() and _KEY.fullmatch(key):  # leaves out unfinished .partial files
                yield key


@lru_cache
def get_object_store() -> ObjectStore:
    settings = get_settings()
    store: ObjectStore
    if settings.storage_driver == "s3":
        from vibe_audit.storage.s3 import S3ObjectStore

        store = S3ObjectStore(
            settings.s3_bucket or "",
            endpoint_url=settings.s3_endpoint_url,
            region=settings.s3_region,
        )
    else:
        store = LocalObjectStore(settings.storage_root)
    if keys := get_key_ring():
        from vibe_audit.storage.encrypted import EncryptedObjectStore

        store = EncryptedObjectStore(store, keys, allow_plain=settings.environment != "production")
    return store
