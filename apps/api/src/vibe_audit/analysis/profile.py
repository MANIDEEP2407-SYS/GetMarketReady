"""Deterministic inventory of a source tree: services, manifests, dependencies and frameworks."""

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from vibe_audit.analysis.sources import SourceFile

FRAMEWORKS = {
    # JavaScript and TypeScript packages
    "next": "Next.js",
    "react": "React",
    "vue": "Vue",
    "nuxt": "Nuxt",
    "svelte": "Svelte",
    "@sveltejs/kit": "SvelteKit",
    "@remix-run/node": "Remix",
    "express": "Express",
    "fastify": "Fastify",
    "koa": "Koa",
    "hono": "Hono",
    "@nestjs/core": "NestJS",
    # Python distributions
    "fastapi": "FastAPI",
    "flask": "Flask",
    "django": "Django",
    "starlette": "Starlette",
}

_REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_PRISMA_PROVIDER = re.compile(r'datasource\s+\w+\s*\{[^}]*provider\s*=\s*"(\w+)"', re.S)


@dataclass
class Service:
    root: str  # "" for the repository root, else "web/" etc.
    name: str
    manifests: list[str] = field(default_factory=list)
    dependencies: set[str] = field(default_factory=set)
    # (path, line number, text) of the manifest line that names or declares the service
    declared_at: tuple[str, int, str] | None = None

    @property
    def frameworks(self) -> list[str]:
        return sorted({FRAMEWORKS[d] for d in self.dependencies if d in FRAMEWORKS})

    def as_dict(self) -> dict:
        return {
            "root": self.root or ".",
            "name": self.name,
            "manifests": self.manifests,
            "frameworks": self.frameworks,
            "dependency_count": len(self.dependencies),
        }


@dataclass
class Profile:
    services: list[Service]
    prisma_provider: str | None = None
    unreadable_manifests: list[str] = field(default_factory=list)

    def service_for(self, path: str) -> Service:
        """The service whose root is the longest prefix of the path."""
        best = None
        for service in self.services:
            if path.startswith(service.root) and (
                best is None or len(service.root) > len(best.root)
            ):
                best = service
        if best is None:  # build_profile always adds a root service
            raise LookupError(path)
        return best


def _manifest_dependencies(file: SourceFile) -> tuple[str | None, set[str]]:
    name = PurePosixPath(file.path).name
    if name == "package.json":
        data = json.loads(file.text)
        if not isinstance(data, dict):
            raise ValueError("not an object")
        deps: set[str] = set()
        for section in ("dependencies", "devDependencies", "peerDependencies"):
            if isinstance(data.get(section), dict):
                deps |= set(data[section])
        package = data.get("name")
        return (package if isinstance(package, str) else None), deps
    if name == "pyproject.toml":
        data = tomllib.loads(file.text)
        project = data.get("project", {})
        deps = {
            m[1].lower() for d in project.get("dependencies", []) if (m := _REQUIREMENT.match(d))
        }
        poetry = data.get("tool", {}).get("poetry", {})
        deps |= {d.lower() for d in poetry.get("dependencies", {}) if d.lower() != "python"}
        package = project.get("name") or poetry.get("name")
        return (package if isinstance(package, str) else None), deps
    # requirements*.txt
    deps = set()
    for line in file.text.splitlines():
        if line.strip().startswith(("#", "-")):
            continue
        if match := _REQUIREMENT.match(line):
            deps.add(match[1].lower())
    return None, deps


def _declaring_line(file: SourceFile) -> tuple[str, int, str]:
    lines = file.text.splitlines() or [""]
    for number, text in enumerate(lines, 1):
        if re.match(r'\s*"?name"?\s*[:=]', text):
            return file.path, number, text
    first = next((i for i, t in enumerate(lines, 1) if t.strip()), 1)
    return file.path, first, lines[first - 1]


def is_manifest(path: str) -> bool:
    name = PurePosixPath(path).name
    return name in ("package.json", "pyproject.toml") or bool(
        re.fullmatch(r"requirements[\w.-]*\.txt", name)
    )


def build_profile(files: list[SourceFile]) -> Profile:
    services: dict[str, Service] = {}
    profile = Profile(services=[])
    for file in sorted(files, key=lambda f: f.path):
        if file.path.endswith("schema.prisma") and (m := _PRISMA_PROVIDER.search(file.text)):
            profile.prisma_provider = m[1]
        if not is_manifest(file.path):
            continue
        parent = str(PurePosixPath(file.path).parent)
        root = "" if parent == "." else parent + "/"
        try:
            package, deps = _manifest_dependencies(file)
        except (ValueError, tomllib.TOMLDecodeError, AttributeError, TypeError):
            profile.unreadable_manifests.append(file.path)
            continue
        service = services.setdefault(
            root, Service(root=root, name=root.rstrip("/").rsplit("/", 1)[-1] or "app")
        )
        if package and not service.manifests:
            service.name = package
        if service.declared_at is None or package:
            service.declared_at = _declaring_line(file)
        service.manifests.append(file.path)
        service.dependencies |= deps
    services.setdefault("", Service(root="", name="app"))
    # Names must be unique: they key the service components.
    seen: dict[str, int] = {}
    for service in sorted(services.values(), key=lambda s: s.root):
        if service.name in seen:
            seen[service.name] += 1
            service.name = f"{service.name} ({service.root.rstrip('/') or 'root'})"
        else:
            seen[service.name] = 1
    profile.services = sorted(services.values(), key=lambda s: s.root)
    return profile
