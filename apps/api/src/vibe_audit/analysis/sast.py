"""Pattern-based security checks of source text. Deterministic: the same input gives the same hits.

These rules are written for this project (see the scanner-licensing risk in docs/milestones.md).
They read one line at a time, so they miss anything spread over several lines and anything that
needs data-flow tracing; every finding says so.
"""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

from vibe_audit.analysis.redact import REDACTED, redact
from vibe_audit.analysis.sources import SourceFile

TOOL = "vibe-audit/sast"
TOOL_VERSION = "1.0"

CODE_SUFFIXES = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte"}
PY_SUFFIXES = {".py"}
LONG_LINE = 1000  # minified or generated code; not worth pattern-matching

_TEST_PATH = re.compile(
    r"(?:^|/)(?:tests?|__tests__|__mocks__|e2e|cypress|fixtures?|examples?|docs?)/"
    r"|\.(?:test|spec|stories)\.[cm]?[jt]sx?$|(?:^|/)(?:test_[^/]*|[^/]*_test|conftest)\.py$"
)
_MINIFIED = re.compile(r"[.-]min\.[cm]?js$|\.bundle\.js$|(?:^|/)vendor[s]?/")
_PLACEHOLDER = re.compile(
    r"example|changeme|change-me|placeholder|your[_-]|xxx|<|\$\{|dummy|sample|redacted|test",
    re.I,
)

_TOKENS = [
    re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{16,}"),
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{60,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{20,}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
]
_ASSIGNMENT = re.compile(
    r"""(?ix)
    \b[\w.-]*(?:secret|password|passwd|api[_-]?key|private[_-]?key|access[_-]?token)[\w-]*
    ["']?\s*[:=]\s*
    (["'`])([^"'`\s]{8,})\1
    """
)

_CODE_RULES: dict[str, list[re.Pattern[str]]] = {
    "SEC-SQL-INJECTION": [
        re.compile(
            r"""\.(?:query|execute|raw|\$?queryRawUnsafe|\$?executeRawUnsafe)\s*\(\s*"""
            r"""(?:`[^`]*(?:select|insert|update|delete)[^`]*\$\{"""
            r"""|(["'])[^"']*(?:select|insert|update|delete)[^"']*\1\s*\+)""",
            re.I,
        ),
    ],
    "SEC-COMMAND-INJECTION": [
        re.compile(r"""\bexec(?:Sync)?\s*\(\s*(?:`[^`]*\$\{|(["'])[^"']*\1\s*\+)"""),
        re.compile(r"""\bspawn(?:Sync)?\s*\([^)]*shell\s*:\s*true"""),
    ],
    "SEC-CODE-EVAL": [
        re.compile(r"""(?<![\w.$])eval\s*\(\s*(?!['"`)])"""),
        re.compile(r"""\bnew\s+Function\s*\(\s*(?!\))"""),
    ],
    "SEC-TLS-VERIFY-OFF": [
        re.compile(r"""rejectUnauthorized\s*:\s*false"""),
        re.compile(r"""NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*['"]?0"""),
    ],
    "SEC-JWT-UNVERIFIED": [
        re.compile(r"""algorithms\s*:\s*\[\s*['"]none['"]""", re.I),
        re.compile(r"""ignoreExpiration\s*:\s*true"""),
    ],
    "SEC-RAW-HTML": [
        re.compile(r"""dangerouslySetInnerHTML\s*=\s*\{\{\s*__html\s*:\s*(?!['"`])"""),
        re.compile(r"""\.(?:innerHTML|outerHTML)\s*=(?!=)\s*(?!['"`]|\s*$)"""),
        re.compile(r"""\bv-html\s*="""),
    ],
    "SEC-WEAK-PASSWORD-HASH": [
        re.compile(r"""createHash\(\s*['"](?:md5|sha1)['"]\s*\).*passw""", re.I),
    ],
}
_PY_RULES: dict[str, list[re.Pattern[str]]] = {
    "SEC-SQL-INJECTION": [
        re.compile(
            r"""\.execute(?:many)?\s*\(\s*(?:f["'][^"']*(?:select|insert|update|delete)"""
            r"""|(["'])[^"']*(?:select|insert|update|delete)[^"']*\1\s*(?:%|\+|\.format))""",
            re.I,
        ),
    ],
    "SEC-COMMAND-INJECTION": [
        re.compile(r"""\bsubprocess\.\w+\([^)]*shell\s*=\s*True"""),
        re.compile(r"""\bos\.(?:system|popen)\s*\(\s*(?:f["']|[^'")\s])"""),
    ],
    "SEC-CODE-EVAL": [
        re.compile(r"""(?<![\w.])(?:eval|exec)\s*\(\s*(?!['")])"""),
    ],
    "SEC-TLS-VERIFY-OFF": [
        re.compile(r"""\bverify\s*=\s*False"""),
        re.compile(r"""_create_unverified_context|CERT_NONE"""),
    ],
    "SEC-JWT-UNVERIFIED": [
        re.compile(r"""verify_signature['"]?\s*:\s*False"""),
        re.compile(r"""algorithms\s*=\s*\[\s*['"]none['"]""", re.I),
    ],
    "SEC-DEBUG-MODE": [
        re.compile(r"""\.run\([^)]*debug\s*=\s*True"""),
        re.compile(r"""^DEBUG\s*=\s*True\b"""),
    ],
    "SEC-WEAK-PASSWORD-HASH": [
        re.compile(r"""hashlib\.(?:md5|sha1)\(.*passw""", re.I),
    ],
}


@dataclass(frozen=True)
class Hit:
    rule: str
    source: str
    path: str
    line: int
    excerpt: str


def _excerpt(line: str) -> str:
    return redact(line.strip())[:240]


def _is_test(path: str) -> bool:
    return bool(_TEST_PATH.search(path))


def scan(source: str, files: list[SourceFile]) -> list[Hit]:
    """Return one hit per (rule, file, line). Test and example code is checked for secrets only."""
    hits: list[Hit] = []
    for file in files:
        suffix = PurePosixPath(file.path).suffix.lower()
        rules = (
            _CODE_RULES if suffix in CODE_SUFFIXES else _PY_RULES if suffix in PY_SUFFIXES else {}
        )
        if _is_test(file.path) or _MINIFIED.search(file.path):
            rules = {}  # test code and minified bundles: secrets only
        for number, line in enumerate(file.text.splitlines(), 1):
            if len(line) > LONG_LINE:
                continue
            found: set[str] = set()
            if any(p.search(line) for p in _TOKENS) and "EXAMPLE" not in line:
                found.add("SEC-SECRET-TOKEN")
            elif not _is_test(file.path) and suffix in CODE_SUFFIXES | PY_SUFFIXES:
                match = _ASSIGNMENT.search(line)
                if match and not _PLACEHOLDER.search(match[2]) and "process.env" not in line:
                    found.add("SEC-SECRET-ASSIGNMENT")
            for rule, patterns in rules.items():
                if any(p.search(line) for p in patterns):
                    found.add(rule)
            for rule in sorted(found):
                excerpt = _excerpt(line)
                if rule.startswith("SEC-SECRET") and REDACTED not in excerpt:
                    excerpt = "[line withheld: it contains the credential]"
                hits.append(Hit(rule, source, file.path, number, excerpt))
    return hits


def credential_file_hits(source: str, paths: list[str]) -> list[Hit]:
    return [
        Hit("SEC-CREDENTIAL-FILE", source, path, 1, "[file not read]")
        for path in paths
        if not _is_test(path)
    ]
