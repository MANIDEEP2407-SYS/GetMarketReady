"""Encrypts objects before they reach a store (a disk or a bucket).

Format: `VBF1`, the length and bytes of a wrapped data key, then 1 MB chunks sealed with
AES-256-GCM.
Every object has its own data key, wrapped by the key ring and bound to the object's storage key.
A chunk's nonce is its number plus a last-chunk flag, so chunks cannot be reordered, dropped or cut
off without the read failing.
"""

import hashlib
import io
import os
from collections.abc import Iterator
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from vibe_audit.core.crypto import DecryptionError, KeyRing
from vibe_audit.storage.objects import ObjectStore, StoredObject

MAGIC = b"VBF1"
CHUNK = 1024 * 1024
TAG = 16


def _nonce(number: int, last: bool) -> bytes:
    return number.to_bytes(11, "big") + (b"\x01" if last else b"\x00")


class _Sealed(io.RawIOBase):
    """Reads the encrypted form of a plain stream, hashing the plain bytes on the way."""

    def __init__(self, data: BinaryIO, header: bytes, cipher: AESGCM):
        self.hasher, self.size = hashlib.sha256(), 0
        self._parts = self._seal(data, header, cipher)
        self._buffer = b""

    def _seal(self, data: BinaryIO, header: bytes, cipher: AESGCM) -> Iterator[bytes]:
        yield header
        number, chunk = 0, self._chunk(data)
        while True:
            following = self._chunk(data) if len(chunk) == CHUNK else b""
            yield cipher.encrypt(_nonce(number, last=not following), chunk, None)
            if not following:
                return
            number, chunk = number + 1, following

    def _chunk(self, data: BinaryIO) -> bytes:
        parts, wanted = [], CHUNK
        while wanted and (part := data.read(wanted)):  # a stream may return less than asked
            parts.append(part)
            wanted -= len(part)
        chunk = b"".join(parts)
        self.hasher.update(chunk)
        self.size += len(chunk)
        return chunk

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        while size < 0 or len(self._buffer) < size:
            part = next(self._parts, None)
            if part is None:
                break
            self._buffer += part
        size = len(self._buffer) if size < 0 else size
        out, self._buffer = self._buffer[:size], self._buffer[size:]
        return out


class EncryptedObjectStore:
    def __init__(self, inner: ObjectStore, keys: KeyRing, *, allow_plain: bool):
        # allow_plain reads objects stored before encryption was turned on. Production refuses them,
        # so nobody who can write to the storage can plant an object that was never encrypted.
        self.inner, self.keyring, self.allow_plain = inner, keys, allow_plain

    def put(self, key: str, data: BinaryIO) -> StoredObject:
        data_key = os.urandom(32)
        wrapped = self.keyring.encrypt(data_key, f"object:{key}")
        header = MAGIC + len(wrapped).to_bytes(2, "big") + wrapped
        sealed = _Sealed(data, header, AESGCM(data_key))
        self.inner.put(key, sealed)
        # Callers record the hash and size of what they stored, not of its encrypted form.
        return StoredObject(key, sealed.hasher.hexdigest(), sealed.size)

    def open(self, key: str) -> BinaryIO:
        """The plain object, in memory: uploads are capped at 100 MB, and a decrypted copy on
        disk would defeat the purpose."""
        out = io.BytesIO()
        for chunk in self.chunks(key):
            out.write(chunk)
        out.seek(0)
        return out

    def chunks(self, key: str) -> Iterator[bytes]:
        """The plain object piece by piece. Each piece is genuine, but only a reader that reaches
        the end without an error knows that nothing was cut off."""
        with self.inner.open(key) as raw:
            magic = raw.read(4)
            if magic != MAGIC:
                if not self.allow_plain:
                    raise DecryptionError(f"object {key} is not encrypted")
                yield magic
                while plain := raw.read(CHUNK):
                    yield plain
                return
            wrapped = raw.read(int.from_bytes(raw.read(2), "big"))
            cipher, number = AESGCM(self.keyring.decrypt(wrapped, f"object:{key}")), 0
            sealed = raw.read(CHUNK + TAG)
            while True:
                following = raw.read(CHUNK + TAG)
                try:
                    plain = cipher.decrypt(_nonce(number, last=not following), sealed, None)
                except (InvalidTag, ValueError):
                    raise DecryptionError(f"object {key} was altered") from None
                yield plain
                if not following:
                    return
                number, sealed = number + 1, following

    def is_current(self, key: str) -> bool:
        """Whether the object is encrypted under the current key."""
        with self.inner.open(key) as raw:
            if raw.read(4) != MAGIC:
                return False
            wrapped = raw.read(int.from_bytes(raw.read(2), "big"))
        return self.keyring.key_id(wrapped) == self.keyring.current

    def delete(self, key: str) -> None:
        self.inner.delete(key)

    def prune(self, prefix: str, max_age_seconds: float) -> int:
        return self.inner.prune(prefix, max_age_seconds)

    def keys(self) -> Iterator[str]:
        return self.inner.keys()
