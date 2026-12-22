"""Time-based one-time codes (RFC 6238: SHA-1, 6 digits, 30 seconds) and recovery codes."""

import base64
import hashlib
import hmac
import secrets
import time
from urllib.parse import quote

STEP = 30
DRIFT = 1  # steps accepted either side, for clocks that disagree a little
ISSUER = "Vibe Audit AI"


def new_secret() -> bytes:
    return secrets.token_bytes(20)


def readable(secret: bytes) -> str:
    return base64.b32encode(secret).decode()


def code_at(secret: bytes, step: int) -> str:
    mac = hmac.new(secret, step.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = mac[-1] & 15
    number = int.from_bytes(mac[offset : offset + 4], "big") & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def matching_step(secret: bytes, code: str, now: float | None = None) -> int | None:
    """The time step this code belongs to, or None. Compares every candidate in constant time."""
    current = int((time.time() if now is None else now) // STEP)
    found = None
    for step in range(current - DRIFT, current + DRIFT + 1):
        if hmac.compare_digest(code_at(secret, step).encode(), code.encode()):
            found = step
    return found


def uri(secret: bytes, email: str) -> str:
    label = quote(f"{ISSUER}:{email}")
    return f"otpauth://totp/{label}?secret={readable(secret)}&issuer={quote(ISSUER)}"


def new_recovery_codes(count: int = 10) -> list[str]:
    """50 random bits each: too many to guess under the sign-in limits."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    raw = ["".join(secrets.choice(alphabet) for _ in range(10)) for _ in range(count)]
    return [f"{r[:5]}-{r[5:]}" for r in raw]


def normalise(code: str) -> str:
    return code.strip().lower().replace(" ", "").replace("-", "")
