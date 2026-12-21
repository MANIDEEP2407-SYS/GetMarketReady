"""What the builder's model may return, and the rules every generated file must pass.

Generated files are data. They are stored as an archive and read back as text; nothing here, or
anywhere else in the platform, executes them. A reply that breaks a rule is rejected whole and
no checkpoint is made.
"""

import difflib
import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

from pydantic import BaseModel, Field

from vibe_audit.core.settings import Settings

ALLOWED_SUFFIXES = {
    ".js", ".mjs", ".cjs", ".ts", ".json", ".html", ".css", ".md", ".txt", ".svg", ".sql",
}  # fmt: skip
ALLOWED_NAMES = {".gitignore", ".env.example", "Procfile", "LICENSE"}
FORBIDDEN_PARTS = {"node_modules", ".git"}
ZIP_TIME = (1980, 1, 1, 0, 0, 0)  # fixed, so the same files always make the same archive
MAX_DIFF_LINES = 2000


class Rejected(Exception):
    """The model's reply broke a file rule. The message is safe to show."""


# --- the model's replies ----------------------------------------------------------------------


class PlannedFeature(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=600)


class PlannedFile(BaseModel):
    path: str = Field(min_length=1, max_length=200)
    purpose: str = Field(max_length=300)


class Plan(BaseModel):
    summary: str = Field(min_length=1, max_length=1500)
    features: list[PlannedFeature] = Field(min_length=1, max_length=15)
    files: list[PlannedFile] = Field(min_length=1, max_length=60)
    run: str = Field(max_length=200)  # how a person would start it, for the README


class GeneratedFile(BaseModel):
    path: str = Field(min_length=1, max_length=200)
    content: str


class Generation(BaseModel):
    summary: str = Field(min_length=1, max_length=1500)
    files: list[GeneratedFile] = Field(max_length=60)
    delete: list[str] = Field(default=[], max_length=60)


def _object(properties: dict, required: list[str]) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


TEXT = {"type": "string"}
PLAN_SCHEMA = _object(
    {
        "summary": TEXT,
        "features": {
            "type": "array",
            "items": _object({"name": TEXT, "description": TEXT}, ["name", "description"]),
        },
        "files": {
            "type": "array",
            "items": _object({"path": TEXT, "purpose": TEXT}, ["path", "purpose"]),
        },
        "run": TEXT,
    },
    ["summary", "features", "files", "run"],
)
GENERATION_SCHEMA = _object(
    {
        "summary": TEXT,
        "files": {
            "type": "array",
            "items": _object({"path": TEXT, "content": TEXT}, ["path", "content"]),
        },
        "delete": {"type": "array", "items": TEXT},
    },
    ["summary", "files", "delete"],
)


# --- file rules -------------------------------------------------------------------------------


def check_path(path: str) -> str:
    """A relative POSIX path inside the project, of a kind the builder writes. Returns it."""
    if not isinstance(path, str) or not 0 < len(path) <= 200:
        raise Rejected("A file path is empty or too long.")
    if re.search(r"[\x00-\x1f\\:*?\"<>|]", path) or path.startswith("/"):
        raise Rejected(f"The file path {path[:80]!r} is not allowed.")
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts) or FORBIDDEN_PARTS & set(parts):
        raise Rejected(f"The file path {path[:80]!r} is not allowed.")
    name = parts[-1]
    hidden = any(p.startswith(".") for p in parts[:-1]) or (
        name.startswith(".") and name not in ALLOWED_NAMES
    )
    if hidden or (
        PurePosixPath(name).suffix.lower() not in ALLOWED_SUFFIXES and name not in ALLOWED_NAMES
    ):
        raise Rejected(f"The builder does not write files like {path[:80]!r}.")
    return path


def apply(base: dict[str, str], reply: Generation, settings: Settings) -> dict[str, str]:
    """The project's files after a reply. Raises Rejected, leaving nothing half-applied."""
    files = dict(base)
    for path in reply.delete:
        if path not in files:
            raise Rejected(f"The reply deletes {path[:80]!r}, which does not exist.")
        del files[path]
    seen: set[str] = set()
    for f in reply.files:
        path = check_path(f.path)
        if path in seen:
            raise Rejected(f"The reply writes {path[:80]!r} twice.")
        seen.add(path)
        if "\x00" in f.content:
            raise Rejected(f"{path[:80]} is not a text file.")
        if len(f.content.encode()) > settings.builder_max_file_bytes:
            raise Rejected(f"{path[:80]} is larger than {settings.builder_max_file_bytes:,} bytes.")
        files[path] = f.content
    if not files:
        raise Rejected("The reply leaves the project without files.")
    if len(files) > settings.builder_max_files:
        raise Rejected(f"The project would have more than {settings.builder_max_files} files.")
    total = sum(len(c.encode()) for c in files.values())
    if total > settings.builder_max_total_bytes:
        raise Rejected(
            f"The project would be larger than {settings.builder_max_total_bytes:,} bytes."
        )
    for path, content in files.items():
        if path.endswith(".json"):
            try:
                json.loads(content)
            except ValueError:
                raise Rejected(f"{path[:80]} is not valid JSON.") from None
    return files


# --- archives and diffs -----------------------------------------------------------------------


@dataclass(frozen=True)
class Packed:
    data: bytes
    manifest: list[dict]


def pack(files: dict[str, str]) -> Packed:
    buffer = io.BytesIO()
    manifest = []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            data = files[path].encode()
            info = zipfile.ZipInfo(path, ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16  # a regular file, never a link
            archive.writestr(info, data)
            manifest.append(
                {"path": path, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            )
    return Packed(buffer.getvalue(), manifest)


def unpack(data: bytes) -> dict[str, str]:
    """Read back an archive this module wrote. Paths are checked again on the way in."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {
            check_path(info.filename): archive.read(info).decode()
            for info in archive.infolist()
            if not info.is_dir()
        }


def diff(before: dict[str, str], after: dict[str, str]) -> list[dict]:
    """Per-file changes between two versions, as unified diffs, capped in length."""
    changes = []
    budget = MAX_DIFF_LINES
    for path in sorted(before.keys() | after.keys()):
        old, new = before.get(path), after.get(path)
        if old == new:
            continue
        status = "added" if old is None else "deleted" if new is None else "changed"
        lines = list(
            difflib.unified_diff(
                (old or "").splitlines(),
                (new or "").splitlines(),
                f"a/{path}" if old is not None else "/dev/null",
                f"b/{path}" if new is not None else "/dev/null",
                lineterm="",
            )
        )
        shown, budget = lines[: max(budget, 0)], budget - len(lines)
        changes.append(
            {
                "path": path,
                "status": status,
                "added": sum(1 for line in lines[2:] if line.startswith("+")),
                "removed": sum(1 for line in lines[2:] if line.startswith("-")),
                "diff": "\n".join(shown),
                "truncated": len(shown) < len(lines),
            }
        )
    return changes
