"""Exactly pinned dependencies, and published advisories for them from OSV (https://osv.dev).

Only exact versions are looked up: a lockfile or an `==` pin. Ranges in package.json or
pyproject.toml are counted and reported as not checked, never guessed.
"""

import json
import re
import tomllib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import PurePosixPath

import httpx

from vibe_audit.analysis.sources import SourceFile
from vibe_audit.contracts import Severity

TOOL = "vibe-audit/dependencies+osv"
TOOL_VERSION = "1.0"
BATCH = 500
DETAIL_WORKERS = 6


@dataclass
class Package:
    ecosystem: str  # OSV ecosystem name: npm, PyPI
    name: str
    version: str
    source: str
    path: str
    line: int
    dev: bool = False


@dataclass
class Manifests:
    packages: list[Package] = field(default_factory=list)
    lockfiles: list[str] = field(default_factory=list)
    unpinned: dict[str, int] = field(default_factory=dict)  # manifest path -> entries not pinned
    unreadable: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Advisory:
    id: str
    aliases: tuple[str, ...]
    summary: str
    severity: Severity
    severity_known: bool
    fixed: tuple[str, ...]

    @property
    def url(self) -> str:
        return f"https://osv.dev/vulnerability/{self.id}"


_REQ = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*==\s*([A-Za-z0-9.+!_-]+)")
_LOCK_KEY = re.compile(r'^\s*"((?:[^"]*/)?node_modules/[^"]+)"\s*:\s*\{')


def _npm_lock(source: str, file: SourceFile, out: Manifests) -> None:
    data = json.loads(file.text)
    lines = {
        m[1]: n for n, line in enumerate(file.text.splitlines(), 1) if (m := _LOCK_KEY.match(line))
    }
    if isinstance(data.get("packages"), dict):
        for key, info in data["packages"].items():
            if not key or "node_modules/" not in key or not isinstance(info, dict):
                continue
            if info.get("link") or not info.get("version"):
                continue
            name = key.rsplit("node_modules/", 1)[1]
            out.packages.append(
                Package(
                    "npm",
                    name,
                    str(info["version"]),
                    source,
                    file.path,
                    lines.get(key, 1),
                    dev=bool(info.get("dev")),
                )
            )
        return

    def walk(deps: dict) -> None:  # lockfileVersion 1
        for name, info in deps.items():
            if isinstance(info, dict) and info.get("version"):
                out.packages.append(
                    Package(
                        "npm",
                        name,
                        str(info["version"]),
                        source,
                        file.path,
                        1,
                        bool(info.get("dev")),
                    )
                )
                walk(info.get("dependencies") or {})

    walk(data.get("dependencies") or {})


def _toml_lock(source: str, file: SourceFile, out: Manifests) -> None:
    data = tomllib.loads(file.text)
    lines = file.text.splitlines()
    for package in data.get("package", []):
        name, version = package.get("name"), package.get("version")
        if not name or not version:
            continue
        needle = f'name = "{name}"'
        line = next((n for n, text in enumerate(lines, 1) if text.strip() == needle), 1)
        out.packages.append(Package("PyPI", name, str(version), source, file.path, line))


def _requirements(source: str, file: SourceFile, out: Manifests) -> None:
    unpinned = 0
    for number, line in enumerate(file.text.splitlines(), 1):
        text = line.split("#", 1)[0].strip()
        if not text or text.startswith(("-", "git+", "http")):
            continue
        if match := _REQ.match(text):
            out.packages.append(Package("PyPI", match[1], match[2], source, file.path, number))
        else:
            unpinned += 1
    if unpinned:
        out.unpinned[file.path] = unpinned


def collect(source: str, files: list[SourceFile]) -> Manifests:
    out = Manifests()
    folders_with_lock = set()
    for file in files:
        name = PurePosixPath(file.path).name.lower()
        try:
            if name in ("package-lock.json", "npm-shrinkwrap.json"):
                _npm_lock(source, file, out)
            elif name in ("poetry.lock", "uv.lock", "pdm.lock"):
                _toml_lock(source, file, out)
            elif name.startswith("requirements") and name.endswith(".txt"):
                _requirements(source, file, out)
            else:
                continue
        except (ValueError, TypeError, KeyError, tomllib.TOMLDecodeError):
            out.unreadable.append(file.path)
            continue
        out.lockfiles.append(file.path)
        folders_with_lock.add(str(PurePosixPath(file.path).parent))
    for file in files:  # manifests whose dependencies are ranges with no lockfile beside them
        path = PurePosixPath(file.path)
        if path.name == "package.json" and str(path.parent) not in folders_with_lock:
            try:
                data = json.loads(file.text)
            except ValueError:
                continue
            count = sum(len(data.get(k) or {}) for k in ("dependencies", "devDependencies"))
            if count:
                out.unpinned[file.path] = count
    # one entry per exact package version; a version used only for development stays marked
    merged: dict[tuple[str, str, str], Package] = {}
    for package in out.packages:
        key = (package.ecosystem, package.name.lower(), package.version)
        if key in merged:
            merged[key].dev = merged[key].dev and package.dev
        else:
            merged[key] = package
    out.packages = list(merged.values())
    return out


_LABELS = {
    "CRITICAL": Severity.CRITICAL,
    "HIGH": Severity.HIGH,
    "MODERATE": Severity.MEDIUM,
    "MEDIUM": Severity.MEDIUM,
    "LOW": Severity.LOW,
}


def _advisory(data: dict, package: Package) -> Advisory:
    label = str((data.get("database_specific") or {}).get("severity", "")).upper()
    fixed = []
    for affected in data.get("affected", []):
        pkg = affected.get("package") or {}
        if pkg.get("name", "").lower() != package.name.lower():
            continue
        for range_ in affected.get("ranges", []):
            fixed += [e["fixed"] for e in range_.get("events", []) if "fixed" in e]
    return Advisory(
        id=data["id"],
        aliases=tuple(data.get("aliases") or ()),
        summary=(data.get("summary") or data.get("details") or data["id"]).strip()[:300],
        severity=_LABELS.get(label, Severity.MEDIUM),
        severity_known=label in _LABELS,
        fixed=tuple(dict.fromkeys(fixed)),
    )


class OsvUnavailable(Exception):
    pass


def lookup(
    client: httpx.Client, packages: list[Package], *, max_advisories: int
) -> tuple[dict[int, list[Advisory]], bool]:
    """Advisories per package index, and whether the advisory limit cut the lookup short."""
    found: dict[int, list[str]] = defaultdict(list)
    try:
        for start in range(0, len(packages), BATCH):
            chunk = packages[start : start + BATCH]
            body = {
                "queries": [
                    {"package": {"ecosystem": p.ecosystem, "name": p.name}, "version": p.version}
                    for p in chunk
                ]
            }
            response = client.post("/v1/querybatch", json=body)
            response.raise_for_status()
            for offset, result in enumerate(response.json().get("results", [])):
                for vuln in result.get("vulns") or []:
                    found[start + offset].append(vuln["id"])
        ids = list(dict.fromkeys(i for ids in found.values() for i in ids))
        truncated = len(ids) > max_advisories

        def fetch(vuln_id: str) -> dict:
            response = client.get(f"/v1/vulns/{vuln_id}")
            response.raise_for_status()
            return response.json()

        # A few at a time: a framework pinned at an old release can have dozens of advisories.
        with ThreadPoolExecutor(max_workers=DETAIL_WORKERS) as pool:
            wanted = ids[:max_advisories]
            details = dict(zip(wanted, pool.map(fetch, wanted), strict=True))
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise OsvUnavailable(type(exc).__name__) from None
    advisories = {
        index: [_advisory(details[i], packages[index]) for i in ids if i in details]
        for index, ids in found.items()
    }
    return {k: v for k, v in advisories.items() if v}, truncated


def version_key(version: str) -> tuple[tuple[int, ...], bool]:
    main, _, pre = version.partition("-")
    numbers = tuple(int(n) for n in re.findall(r"\d+", main))
    return numbers, not pre and not re.search(r"[a-z]", main, re.I)


def nearest_fix(current: str, fixed: list[str]) -> str | None:
    """The lowest fixed version above the current one, preferring stable releases."""
    now = version_key(current)[0]
    later = [v for v in fixed if version_key(v)[0] > now]
    stable = [v for v in later if version_key(v)[1]]
    choices = stable or later
    return min(choices, key=lambda v: version_key(v)[0]) if choices else None


def upgrade_target(current: str, advisories: list[Advisory]) -> tuple[str | None, bool]:
    """The version that fixes every advisory that lists a fix, and whether any lists none."""
    fixes = [nearest_fix(current, list(a.fixed)) for a in advisories]
    known = [v for v in fixes if v]
    target = max(known, key=lambda v: version_key(v)[0]) if known else None
    return target, len(known) < len(fixes)


ORDER = [Severity.INFORMATIONAL, Severity.LOW, Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL]


def worst(advisories: list[Advisory], *, dev: bool) -> Severity:
    severity = max((a.severity for a in advisories), key=ORDER.index)
    if dev:  # development-only packages do not ship to users; one level lower
        severity = ORDER[max(1, ORDER.index(severity) - 1)]
    return severity
