"""Removes likely secrets from text before it is stored as evidence or shown to anyone."""

import re

_PATTERNS = [
    # Well-known token shapes
    re.compile(r"\b(sk|rk|pk)_(live|test)_[A-Za-z0-9]{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
]
# key = "value" where the key name suggests a secret
_ASSIGNMENT = re.compile(
    r"""(?ix)
    (\b[\w.-]*(?:secret|password|passwd|token|api[_-]?key|private[_-]?key|credential)[\w.-]*
      ["']?\s*[:=]\s*)
    (["'`])([^"'`\s]{6,})\2
    """
)
# credentials inside a URL: scheme://user:password@host
_URL_PASSWORD = re.compile(r"(\b[a-z][a-z0-9+.-]*://[^:/\s@]+:)([^@\s/]+)(@)", re.I)

REDACTED = "[redacted]"


def redact(text: str) -> str:
    text = _URL_PASSWORD.sub(rf"\1{REDACTED}\3", text)
    text = _ASSIGNMENT.sub(lambda m: f"{m[1]}{m[2]}{REDACTED}{m[2]}", text)
    for pattern in _PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text
