"""Validation of submitted sources. Everything handled here is untrusted."""

import ipaddress
import re
import stat
import struct
import zipfile
from collections import Counter
from pathlib import PurePosixPath
from typing import Any, BinaryIO
from urllib.parse import quote, urlsplit, urlunsplit

import httpx

from vibe_audit.core.errors import AppError

MAX_ENTRIES = 20_000
MAX_DIRECTORY_BYTES = 8 * 1024 * 1024
MAX_UNPACKED_BYTES = 500 * 1024 * 1024
MAX_RATIO = 200
RATIO_FLOOR_BYTES = 10 * 1024 * 1024

DOCUMENT_TYPES = {".pdf", ".md", ".txt", ".json", ".yaml", ".yml", ".docx"}
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".lan")


def public_url(raw: str) -> tuple[str, str]:
    """Return (normalised URL, host), rejecting anything that is not plainly a public address.

    This checks the text only. Whatever fetches the URL must also check and pin the resolved
    address at connection time, because DNS can change after this point.
    """

    def bad(message: str) -> AppError:
        return AppError(422, "invalid_url", message, "url")

    try:
        parts = urlsplit(raw.strip())
        host, port = (parts.hostname or "").rstrip("."), parts.port
    except ValueError:
        raise bad("Enter a valid URL, such as https://example.com.") from None
    if parts.scheme not in ("http", "https") or not host:
        raise bad("Enter a full URL that starts with https:// or http://.")
    if parts.username or parts.password:
        raise bad("Remove the username and password from the URL.")

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        try:
            host = host.encode("idna").decode().lower()
        except UnicodeError:
            raise bad("That hostname is not valid.") from None
        last_label = host.rsplit(".", 1)[-1]
        # Numeric last labels are alternative spellings of IP addresses, e.g. 127.1 or 0x7f.1.
        looks_numeric = last_label.isdigit() or last_label.startswith("0x")
        if "." not in host or looks_numeric or host.endswith(_LOCAL_SUFFIXES):
            raise bad(
                "That address is not public. Testing local apps needs the local agent, "
                "which is not available yet."
            ) from None
        if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host):
            raise bad("That hostname is not valid.") from None
    else:
        if not address.is_global:
            raise bad("That is a private or reserved IP address.")

    netloc = f"[{host}]" if ":" in host else host
    if port:
        netloc += f":{port}"
    return urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, "")), host


_GITHUB = re.compile(
    r"(?:https?://(?:www\.)?github\.com/)?"
    r"(?P<owner>[A-Za-z0-9][A-Za-z0-9-]{0,38})/(?P<repo>[A-Za-z0-9._-]{1,100}?)"
    r"(?:\.git)?/?"
)


def parse_github(raw: str) -> tuple[str, str]:
    match = _GITHUB.fullmatch(raw.strip())
    if not match or match["repo"] in (".", ".."):
        raise AppError(
            422,
            "invalid_repository",
            "Enter owner/name or a github.com repository URL.",
            "repository",
        )
    return match["owner"], match["repo"]


def _github_get(client: httpx.Client, path: str, missing: AppError) -> dict[str, Any]:
    try:
        response = client.get(path)
    except httpx.HTTPError:
        raise AppError(
            502, "github_unreachable", "GitHub could not be reached. Try again."
        ) from None
    if response.status_code in (403, 429):
        raise AppError(
            503, "github_rate_limited", "GitHub's rate limit was reached. Try again later."
        )
    if response.status_code >= 500:
        raise AppError(502, "github_unreachable", "GitHub returned an error. Try again.")
    if response.status_code != 200:
        raise missing
    return response.json()


def inspect_github(client: httpx.Client, owner: str, repo: str, ref: str | None) -> dict[str, Any]:
    """Read public metadata and pin the ref to a commit."""
    no_repo = AppError(
        422,
        "repository_not_found",
        "No public repository was found there. Private repositories are not supported yet.",
        "repository",
    )
    info = _github_get(client, f"/repos/{owner}/{repo}", no_repo)
    if info.get("private"):
        raise no_repo
    branch = ref or info["default_branch"]
    no_ref = AppError(422, "ref_not_found", "That branch, tag or commit was not found.", "ref")
    commit = _github_get(client, f"/repos/{owner}/{repo}/commits/{quote(branch, safe='')}", no_ref)
    return {
        "full_name": info["full_name"],
        "default_branch": info["default_branch"],
        "ref": branch,
        "commit_sha": commit["sha"],
        "primary_language": info.get("language"),
    }


def _bad_archive(message: str) -> AppError:
    return AppError(422, "invalid_archive", message, "file")


def _check_directory_size(file: BinaryIO) -> None:
    """Bound the central directory first: zipfile loads all of it into memory."""
    size = file.seek(0, 2)
    file.seek(max(0, size - 65_557 - 20))
    tail = file.read()
    end = tail.rfind(b"PK\x05\x06")
    if end < 0 or len(tail) - end < 22:
        raise _bad_archive("This is not a readable ZIP file.")
    if tail[max(0, end - 20) : end].startswith(b"PK\x06\x07"):
        raise _bad_archive("ZIP64 archives are not supported.")
    (directory_bytes,) = struct.unpack_from("<I", tail, end + 12)
    if directory_bytes > MAX_DIRECTORY_BYTES:
        raise _bad_archive("The archive contains too many files.")


def inspect_archive(file: BinaryIO) -> dict[str, Any]:
    """Check an archive and summarise its listing. Nothing is extracted."""
    _check_directory_size(file)
    file.seek(0)
    try:
        with zipfile.ZipFile(file) as archive:
            entries = archive.infolist()
    except (zipfile.BadZipFile, NotImplementedError, ValueError, struct.error):
        raise _bad_archive("This is not a readable ZIP file.") from None
    finally:
        file.seek(0)

    files = [e for e in entries if not e.is_dir()]
    if not files:
        raise _bad_archive("The archive is empty.")
    if len(entries) > MAX_ENTRIES:
        raise _bad_archive(f"The archive has more than {MAX_ENTRIES:,} entries.")

    for entry in entries:
        # orig_filename, because zipfile rewrites separators and truncates at NUL.
        name = entry.orig_filename
        path = PurePosixPath(name.replace("\\", "/"))
        has_drive = re.match(r"^[A-Za-z]:", name)
        if "\x00" in name or path.is_absolute() or ".." in path.parts or has_drive:
            raise _bad_archive("The archive contains an unsafe file path.")
        if stat.S_ISLNK(entry.external_attr >> 16):
            raise _bad_archive("The archive contains symbolic links. Remove them and try again.")
        if entry.flag_bits & 0x1:
            raise _bad_archive("Password-protected archives are not supported.")

    unpacked = sum(e.file_size for e in files)
    packed = max(1, sum(e.compress_size for e in files))
    if unpacked > MAX_UNPACKED_BYTES:
        raise _bad_archive("The archive is larger than 500 MB when unpacked.")
    if unpacked > RATIO_FLOOR_BYTES and unpacked / packed > MAX_RATIO:
        raise _bad_archive("The archive is compressed suspiciously heavily.")

    extensions = Counter(PurePosixPath(e.filename).suffix.lower() or "(none)" for e in files)
    return {
        "file_count": len(files),
        "unpacked_bytes": unpacked,
        "extensions": dict(extensions.most_common(12)),
    }


def document_type(filename: str) -> str:
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix not in DOCUMENT_TYPES:
        allowed = ", ".join(sorted(t.lstrip(".") for t in DOCUMENT_TYPES))
        raise AppError(422, "invalid_document", f"Use one of these types: {allowed}.", "file")
    return suffix.lstrip(".")


def display_name(filename: str | None) -> str:
    name = PurePosixPath((filename or "").replace("\\", "/")).name
    name = "".join(c for c in name if c.isprintable()).strip()
    return name[-200:] or "unnamed"
