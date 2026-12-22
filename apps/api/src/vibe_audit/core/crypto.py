"""Encryption at rest: AES-256-GCM under keys that never leave the server's configuration.

VIBE_ENCRYPTION_KEYS is a comma-separated list of `id:base64key`. The first key encrypts; every key
listed can decrypt. To rotate, put a new key first, run `python -m vibe_audit.ops rotate-keys`,
then remove the old one.

Each value is bound to a context (what it is and whom it belongs to), so a ciphertext copied to
another row or another storage key does not decrypt.
"""

import base64
import binascii
import os
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from vibe_audit.core.settings import get_settings

MAGIC = b"VBE1"
NONCE = 12


class DecryptionError(Exception):
    """The data was altered, belongs somewhere else, or was encrypted under a key we do not have."""


def new_key() -> str:
    return base64.b64encode(os.urandom(32)).decode()


class KeyRing:
    def __init__(self, keys: dict[str, bytes]):
        if not keys:
            raise ValueError("at least one encryption key is needed")
        self.keys = keys
        self.current = next(iter(keys))

    @classmethod
    def parse(cls, text: str) -> "KeyRing":
        """Errors never repeat the text: it holds keys."""
        keys: dict[str, bytes] = {}
        for number, item in enumerate(filter(None, (i.strip() for i in text.split(","))), 1):
            key_id, _, encoded = item.partition(":")
            try:
                key = base64.b64decode(encoded, validate=True)
            except binascii.Error:
                key = b""
            if not (1 <= len(key_id) <= 32 and key_id.isalnum() and key_id.isascii()):
                raise ValueError(f"encryption key {number}: the id must be 1-32 letters or digits")
            if len(key) != 32:
                raise ValueError(f"encryption key {number}: the key must be 32 bytes in base64")
            if key_id in keys:
                raise ValueError(f"encryption key {number}: its id is used twice")
            keys[key_id] = key
        return cls(keys)

    def encrypt(self, data: bytes, context: str) -> bytes:
        name = self.current.encode()
        head = MAGIC + bytes([len(name)]) + name
        nonce = os.urandom(NONCE)
        sealed = AESGCM(self.keys[self.current]).encrypt(nonce, data, head + context.encode())
        return head + nonce + sealed

    def key_id(self, blob: bytes) -> str:
        if blob[:4] != MAGIC or len(blob) < 5 + blob[4]:
            raise DecryptionError("not an encrypted value")
        return blob[5 : 5 + blob[4]].decode("ascii", errors="replace")

    def decrypt(self, blob: bytes, context: str) -> bytes:
        name = self.key_id(blob)
        key = self.keys.get(name)
        if key is None:
            raise DecryptionError(f"encrypted under a key that is not configured ({name})")
        end = 5 + blob[4]
        head, nonce, sealed = blob[:end], blob[end : end + NONCE], blob[end + NONCE :]
        try:
            return AESGCM(key).decrypt(nonce, sealed, head + context.encode())
        except (InvalidTag, ValueError):
            raise DecryptionError("the data was altered or belongs somewhere else") from None


@lru_cache
def get_key_ring() -> KeyRing | None:
    """None when no key is configured, which only development allows."""
    configured = get_settings().encryption_keys
    return KeyRing.parse(configured.get_secret_value()) if configured else None
