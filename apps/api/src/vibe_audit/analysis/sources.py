"""Reads submitted source code without extracting it to disk. Everything read here is untrusted."""

import hashlib
import tempfile
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import BinaryIO

import httpx

from vibe_audit.applications.intake import github_redirect, inspect_archive, is_link
from vibe_audit.core.errors import AppError
from vibe_audit.jobs.queue import RetryableError

SKIPPED_DIRECTORIES = {
    "node_modules",
    ".git",
    ".hg",
    ".svn",
    "dist",
    "build",
    "out",
    ".next",
    ".nuxt",
    ".svelte-kit",
    ".turbo",
    ".vercel",
    "coverage",
    "vendor",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    "site-packages",
    "target",
    ".idea",
}
TEXT_SUFFIXES = {
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
    ".vue",
    ".svelte",
    ".py",
    ".json",
    ".toml",
    ".txt",
    ".cfg",
    ".ini",
    ".yaml",
    ".yml",
    ".prisma",
    ".md",
    ".lock",
}
# Lockfiles are often larger than source files; they get ten times the per-file limit.
LOCKFILES = {"package-lock.json", "npm-shrinkwrap.json", "poetry.lock", "uv.lock", "pdm.lock"}
LOCKFILE_FACTOR = 10
# Files that hold real credentials are never read.
NEVER_READ = {".env", ".npmrc", ".pypirc", ".netrc", "id_rsa", "id_ed25519"}


@dataclass(frozen=True)
class SourceFile:
    path: str  # relative to the repository root, with "/" separators
    text: str


@dataclass
class ReadStats:
    files_total: int = 0
    files_read: int = 0
    bytes_read: int = 0
    skipped_directory: int = 0
    skipped_type: int = 0
    skipped_large: int = 0
    skipped_secret_file: int = 0
    skipped_binary: int = 0
    skipped_link: int = 0
    secret_files: list[str] = field(default_factory=list)  # paths only; never read
    # Source files that could not be read, and why. A finding may be missing because of these.
    unread: dict[str, str] = field(default_factory=dict)
    stopped_at_limit: bool = False
    languages: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _common_root(names: list[str]) -> str:
    """GitHub archives, and many uploads, wrap everything in one top-level folder."""
    tops = {n.split("/", 1)[0] for n in names}
    if len(tops) == 1 and all("/" in n for n in names):
        return tops.pop() + "/"
    return ""


def read_archive(
    file: BinaryIO, *, max_file_bytes: int, max_total_bytes: int, stats: ReadStats
) -> Iterator[SourceFile]:
    """Yield readable text files. The archive must already have passed inspect_archive."""
    with zipfile.ZipFile(file) as archive:
        entries = [e for e in archive.infolist() if not e.is_dir()]
        root = _common_root([e.filename for e in entries])
        stats.files_total += len(entries)
        for entry in entries:
            if is_link(entry):  # its content is a path; never read it or follow it
                stats.skipped_link += 1
                continue
            path = entry.filename.removeprefix(root)
            pure = PurePosixPath(path)
            if any(part in SKIPPED_DIRECTORIES for part in pure.parts[:-1]):
                stats.skipped_directory += 1
                continue
            name = pure.name.lower()
            if name in NEVER_READ or (name.startswith(".env.") and "example" not in name):
                stats.skipped_secret_file += 1
                stats.secret_files.append(path)
                continue
            if pure.suffix.lower() not in TEXT_SUFFIXES:
                stats.skipped_type += 1
                continue
            limit = max_file_bytes * (LOCKFILE_FACTOR if name in LOCKFILES else 1)
            if entry.file_size > limit:
                stats.skipped_large += 1
                stats.unread[path] = "too large"
                continue
            if stats.bytes_read + entry.file_size > max_total_bytes:
                stats.stopped_at_limit = True
                return
            with archive.open(entry) as member:
                # Read one byte past the declared size: a lying header cannot make us read more.
                data = member.read(limit + 1)
            if len(data) > limit:
                stats.skipped_large += 1
                stats.unread[path] = "too large"
                continue
            if b"\x00" in data[:8192]:
                stats.skipped_binary += 1
                stats.unread[path] = "not plain text"
                continue
            stats.files_read += 1
            stats.bytes_read += len(data)
            suffix = pure.suffix.lower()
            stats.languages[suffix] = stats.languages.get(suffix, 0) + 1
            yield SourceFile(path, data.decode("utf-8", errors="replace"))


@dataclass(frozen=True)
class Download:
    file: BinaryIO
    sha256: str
    size: int


def download_github_archive(
    client: httpx.Client,
    full_name: str,
    commit_sha: str,
    *,
    allowed_hosts: list[str],
    max_bytes: int,
) -> Download:
    """Download a public repository at a pinned commit into a temporary file.

    GitHub answers with a redirect to its download host, after first redirecting to the API's
    /repositories/<id> path if the repository was renamed. Redirects are followed by hand so that
    only the API host and the configured download hosts, over HTTPS, are ever contacted.
    """
    url = f"/repos/{full_name}/zipball/{commit_sha}"
    hosts = {*allowed_hosts, client.base_url.host}
    for _ in range(4):
        try:
            with client.stream("GET", url, follow_redirects=False) as response:
                if response.is_redirect:
                    url = github_redirect(response, hosts)
                    continue
                if response.status_code in (403, 429) or response.status_code >= 500:
                    raise RetryableError(f"GitHub returned {response.status_code}")
                if response.status_code != 200:
                    raise AppError(
                        422, "repository_unavailable", "The repository is no longer available."
                    )
                spool = tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)  # noqa: SIM115
                hasher, size = hashlib.sha256(), 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > max_bytes:
                        spool.close()
                        raise AppError(
                            422,
                            "repository_too_large",
                            f"The repository archive is larger than {max_bytes // 1048576} MB.",
                        )
                    hasher.update(chunk)
                    spool.write(chunk)
                spool.seek(0)
                return Download(spool, hasher.hexdigest(), size)
        except httpx.HTTPError as exc:
            raise RetryableError(f"GitHub could not be reached: {type(exc).__name__}") from None
    raise AppError(502, "unexpected_redirect", "GitHub redirected too many times.")


def check_archive(file: BinaryIO) -> None:
    """The same safety checks as at upload time; repository archives arrive unchecked."""
    inspect_archive(file)
