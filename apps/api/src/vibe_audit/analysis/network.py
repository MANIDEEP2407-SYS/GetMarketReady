"""Static communication map: endpoints, pages, outbound calls, datastores and third parties.

This is pattern-based extraction over source text, not a full parser. It finds what is written
literally: route declarations, calls with literal URLs, and imports of known drivers and SDKs.
Router mount prefixes and URLs assembled at runtime are not resolved, and the coverage record
says so. Nothing here observes traffic.
"""

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from vibe_audit.analysis.profile import Profile, Service
from vibe_audit.analysis.redact import redact
from vibe_audit.analysis.sources import SourceFile

TOOL = "vibe-audit/source-map"
TOOL_VERSION = "1.0"
MAX_LOCATIONS = 20

JS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts", ".vue", ".svelte"}
PY = {".py"}

# package or module -> (kind, display name)
JS_PACKAGES: dict[str, tuple[str, str]] = {
    "pg": ("datastore", "PostgreSQL"),
    "postgres": ("datastore", "PostgreSQL"),
    "@neondatabase/serverless": ("datastore", "PostgreSQL"),
    "@vercel/postgres": ("datastore", "PostgreSQL"),
    "mysql": ("datastore", "MySQL"),
    "mysql2": ("datastore", "MySQL"),
    "mongodb": ("datastore", "MongoDB"),
    "mongoose": ("datastore", "MongoDB"),
    "redis": ("datastore", "Redis"),
    "ioredis": ("datastore", "Redis"),
    "@upstash/redis": ("datastore", "Redis"),
    "better-sqlite3": ("datastore", "SQLite"),
    "sqlite3": ("datastore", "SQLite"),
    "stripe": ("external", "Stripe"),
    "@stripe/stripe-js": ("external", "Stripe"),
    "@supabase/supabase-js": ("external", "Supabase"),
    "firebase": ("external", "Firebase"),
    "firebase-admin": ("external", "Firebase"),
    "openai": ("external", "OpenAI"),
    "@anthropic-ai/sdk": ("external", "Anthropic"),
    "aws-sdk": ("external", "AWS"),
    "@sendgrid/mail": ("external", "SendGrid"),
    "resend": ("external", "Resend"),
    "twilio": ("external", "Twilio"),
    "@sentry/nextjs": ("external", "Sentry"),
    "@sentry/node": ("external", "Sentry"),
    "@sentry/react": ("external", "Sentry"),
    "posthog-js": ("external", "PostHog"),
    "posthog-node": ("external", "PostHog"),
    "@clerk/nextjs": ("external", "Clerk"),
    "algoliasearch": ("external", "Algolia"),
    "@pusher/push-notifications-server": ("external", "Pusher"),
    "pusher": ("external", "Pusher"),
}
PY_MODULES: dict[str, tuple[str, str]] = {
    "psycopg": ("datastore", "PostgreSQL"),
    "psycopg2": ("datastore", "PostgreSQL"),
    "asyncpg": ("datastore", "PostgreSQL"),
    "pymysql": ("datastore", "MySQL"),
    "MySQLdb": ("datastore", "MySQL"),
    "sqlite3": ("datastore", "SQLite"),
    "pymongo": ("datastore", "MongoDB"),
    "motor": ("datastore", "MongoDB"),
    "redis": ("datastore", "Redis"),
    "stripe": ("external", "Stripe"),
    "openai": ("external", "OpenAI"),
    "anthropic": ("external", "Anthropic"),
    "boto3": ("external", "AWS"),
    "sendgrid": ("external", "SendGrid"),
    "twilio": ("external", "Twilio"),
    "sentry_sdk": ("external", "Sentry"),
    "supabase": ("external", "Supabase"),
    "firebase_admin": ("external", "Firebase"),
    "resend": ("external", "Resend"),
}
PRISMA = {
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "mysql": "MySQL",
    "sqlite": "SQLite",
    "mongodb": "MongoDB",
    "sqlserver": "SQL Server",
    "cockroachdb": "CockroachDB",
}
KNOWN_HOSTS = {
    "api.stripe.com": "Stripe",
    "hooks.slack.com": "Slack",
    "slack.com": "Slack",
    "api.openai.com": "OpenAI",
    "api.anthropic.com": "Anthropic",
    "api.github.com": "GitHub",
    "api.sendgrid.com": "SendGrid",
    "api.twilio.com": "Twilio",
    "api.resend.com": "Resend",
    "graph.facebook.com": "Facebook",
    "maps.googleapis.com": "Google Maps",
    "www.googleapis.com": "Google APIs",
}
URL_DB_SCHEMES = {
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "mongodb+srv": "MongoDB",
    "redis": "Redis",
    "rediss": "Redis",
    "sqlite": "SQLite",
}

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
_Q = r"""['"`]"""
_JS_ROUTE = re.compile(
    rf"\b(?:app|router|server|api|routes?)\.(get|post|put|patch|delete|all)\(\s*{_Q}(/[^'\"`]*){_Q}"
)
# Formatters often put the path on the line after the call: `router.get(\n  '/articles/feed',`.
_JS_ROUTE_OPEN = re.compile(
    r"\b(?:app|router|server|api|routes?)\.(get|post|put|patch|delete|all)\(\s*$"
)
_JS_PATH_LINE = re.compile(rf"^\s*{_Q}(/[^'\"`]*){_Q}")
# Tests, mocks and end-to-end suites show how code is checked, not how the application talks.
_TEST_PATH = re.compile(
    r"(?:^|/)(?:tests?|__tests__|__mocks__|e2e|cypress)/"
    r"|\.(?:test|spec)\.[cm]?[jt]sx?$|(?:^|/)(?:test_[^/]*|[^/]*_test|conftest)\.py$"
)
_JS_IMPORT = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)['"]([^'"./][^'"]*)['"]"""
)
_NEXT_HANDLER = re.compile(
    r"export\s+(?:async\s+)?(?:function\s+|const\s+)(GET|POST|PUT|PATCH|DELETE)\b"
)
_JS_FETCH = re.compile(rf"\bfetch\(\s*({_Q})((?:https?://|/)[^'\"`]*)\1")
_JS_AXIOS = re.compile(
    rf"\b(?:axios|ky|got)\.(get|post|put|patch|delete)\(\s*({_Q})((?:https?://|/)[^'\"`]*)\2"
)
_FETCH_METHOD = re.compile(r"""method:\s*['"](\w+)['"]""")
_JS_CORS = re.compile(r"\bcors\(")

_PY_ROUTE = re.compile(
    r"""^\s*@\w+\.(get|post|put|patch|delete|api_route|route)\(\s*['"]([^'"]*)['"]"""
)
_PY_ROUTE_METHODS = re.compile(r"""methods\s*=\s*\[([^\]]*)\]""")
_DJANGO_PATH = re.compile(r"""\b(?:re_)?path\(\s*r?['"]([^'"]*)['"]""")
_PY_IMPORT = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))")
_PY_HTTP = re.compile(
    r"""\b(?:requests|httpx|session|client)\.(get|post|put|patch|delete)\(\s*(['"])(https?://[^'"]*)\2"""
)
_DB_URL = re.compile(r"""['"]([a-z+]+)://[^'"\s]*['"]""")


@dataclass(frozen=True)
class Location:
    source: str
    path: str
    line: int
    excerpt: str

    def as_dict(self) -> dict:
        return {
            "source": self.source,
            "path": self.path,
            "line": self.line,
            "excerpt": self.excerpt,
        }


@dataclass
class Node:
    key: str
    kind: str
    name: str
    service: str | None
    detail: dict = field(default_factory=dict)
    locations: list[Location] = field(default_factory=list)


@dataclass
class Edge:
    source: str
    target: str
    kind: str
    detail: dict = field(default_factory=dict)
    locations: list[Location] = field(default_factory=list)


@dataclass
class Issue:
    rule: str
    component: str  # node key
    path: str
    locations: list[Location] = field(default_factory=list)
    detail: dict = field(default_factory=dict)


@dataclass
class ClientCall:
    method: str
    path: str
    location: Location
    caller: str = ""  # node key, set once the file is attributed


@dataclass
class SourceMap:
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: dict[tuple[str, str, str], Edge] = field(default_factory=dict)
    issues: dict[tuple[str, str, str], Issue] = field(default_factory=dict)
    client_calls: list[ClientCall] = field(default_factory=list)
    files_scanned: int = 0
    test_files_skipped: int = 0

    def node(self, key: str, kind: str, name: str, service: str | None, at: Location, **detail):
        node = self.nodes.setdefault(key, Node(key, kind, name, service, detail))
        _add(node.locations, at)
        return node

    def edge(self, source: str, target: str, kind: str, at: Location, **detail) -> None:
        if source == target:
            return
        edge = self.edges.setdefault((source, target, kind), Edge(source, target, kind, detail))
        _add(edge.locations, at)

    def issue(self, rule: str, component: str, at: Location, **detail) -> None:
        issue = self.issues.setdefault(
            (rule, at.path, component), Issue(rule, component, at.path, detail=detail)
        )
        _add(issue.locations, at)


def _add(locations: list[Location], at: Location) -> None:
    if len(locations) < MAX_LOCATIONS and at not in locations:
        locations.append(at)


def _excerpt(line: str) -> str:
    return redact(line.strip())[:240]


def _package(specifier: str) -> str:
    parts = specifier.split("/")
    return "/".join(parts[:2]) if specifier.startswith("@") else parts[0]


def _segment(part: str) -> str:
    """Normalise one path segment of a file-system route to the ":param" form."""
    if part.startswith("[[...") or part.startswith("[..."):
        return "*"
    if part.startswith("[") and part.endswith("]"):
        return ":" + part.strip("[]")
    return part


def _fs_route(parts: list[str]) -> str:
    kept = [_segment(p) for p in parts if not (p.startswith("(") and p.endswith(")"))]
    kept = [p for p in kept if not p.startswith("@")]  # parallel route slots
    return "/" + "/".join(kept)


def _next_role(service: Service, relative: str) -> tuple[str, str] | None:
    """For Next.js files: ("endpoint"|"page", route), or None."""
    if "next" not in service.dependencies:
        return None
    path = PurePosixPath(relative)
    parts = list(path.parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    if not parts:
        return None
    stem = path.stem
    if parts[0] == "app" and path.suffix in JS:
        if stem == "route":
            return "endpoint", _fs_route(parts[1:-1])
        if stem == "page":
            return "page", _fs_route(parts[1:-1])
    if parts[0] == "pages" and path.suffix in JS:
        inner = parts[1:-1] + ([] if stem == "index" else [stem])
        if inner and inner[0] == "api":
            return "endpoint", _fs_route(inner)
        if not stem.startswith("_"):
            return "page", _fs_route(inner)
    return None


def _route_pattern(path: str) -> re.Pattern[str]:
    """Match a declared route against called paths. Parameters match any one segment."""
    out = []
    for part in path.rstrip("/").split("/"):
        if part == "*" or part.startswith("*"):
            out.append(".*")
        elif re.fullmatch(r":\w+|\{[^}]+\}|<[^>]+>", part):
            out.append(r"[^/]+")
        else:
            out.append(re.escape(part))
    return re.compile("/".join(out) + "/?")


def _endpoint_key(service: str, method: str, path: str) -> str:
    return f"endpoint:{service}:{method} {path}"


class _FileScan:
    """Declarations and usages found in one file, attributed once the file is read."""

    def __init__(self, smap: SourceMap, service: Service, source: str, file: SourceFile):
        self.smap, self.service, self.source, self.file = smap, service, source, file
        self.declared: list[str] = []  # endpoint or page node keys
        self.uses: list[tuple[str, str, Location, dict]] = []  # (target key, edge kind, at)
        self.calls: list[ClientCall] = []
        self.pending: list[tuple[str, Location]] = []  # issues on whatever the file turns out to be

    def at(self, number: int, line: str) -> Location:
        return Location(self.source, self.file.path, number, _excerpt(line))

    def service_key(self) -> str:
        return f"service:{self.service.name}"

    def caller(self) -> str:
        if len(self.declared) == 1:
            return self.declared[0]
        key = self.service_key()
        if key not in self.smap.nodes:
            if self.service.declared_at:
                path, number, text = self.service.declared_at
                first = Location(self.source, path, number, _excerpt(text))
            else:  # files outside any manifest: the first file that used something
                first = self.at(1, self.file.text.splitlines()[0] if self.file.text else "")
            self.smap.node(
                key,
                "service",
                self.service.name,
                self.service.name,
                first,
                root=self.service.root or ".",
                frameworks=self.service.frameworks,
            )
        return key

    def finish(self) -> None:
        if not (self.uses or self.calls or self.pending):
            return
        caller = self.caller()
        for rule, at in self.pending:
            self.smap.issue(rule, caller, at)
        for target, kind, at, detail in self.uses:
            self.smap.edge(caller, target, kind, at, **detail)
        for call in self.calls:
            call.caller = caller
            self.smap.client_calls.append(call)


def _use_external(scan: _FileScan, name: str, at: Location, **detail) -> None:
    key = f"external:{name}"
    scan.smap.node(key, "external", name, None, at)
    scan.uses.append((key, "calls_external", at, detail))


def _use_datastore(scan: _FileScan, name: str, at: Location, **detail) -> None:
    key = f"datastore:{name}"
    scan.smap.node(key, "datastore", name, None, at)
    scan.uses.append((key, "uses", at, detail))


def _outbound_url(scan: _FileScan, method: str, url: str, at: Location, number: int) -> None:
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return
    if not host or "${" in host or "{" in host:
        return
    name = KNOWN_HOSTS.get(host, host)
    _use_external(scan, name, at, method=method, host=host)
    local = host in ("localhost", "127.0.0.1", "0.0.0.0") or "." not in host  # noqa: S104
    if parts.scheme == "http" and not local:
        scan.smap.issue("NET-PLAINTEXT-HTTP", f"external:{name}", at, host=host)


def _scan_js(scan: _FileScan, lines: list[str], profile: Profile) -> None:
    role = _next_role(scan.service, scan.file.path.removeprefix(scan.service.root))
    service = scan.service.name
    if role and role[0] == "page":
        key = f"page:{service}:{role[1]}"
        scan.smap.node(key, "page", role[1], service, scan.at(1, lines[0] if lines else ""))
        scan.declared.append(key)

    handlers_found = False
    for number, line in enumerate(lines, 1):
        if role and role[0] == "endpoint" and (m := _NEXT_HANDLER.search(line)):
            key = _endpoint_key(service, m[1], role[1])
            scan.smap.node(
                key,
                "endpoint",
                f"{m[1]} {role[1]}",
                service,
                scan.at(number, line),
                method=m[1],
                path=role[1],
                framework="Next.js",
            )
            scan.declared.append(key)
            handlers_found = True
        route = None
        if m := _JS_ROUTE.search(line):
            route = (m[1], m[2], number, line)
        elif (
            (m := _JS_ROUTE_OPEN.search(line))
            and number < len(lines)
            and (path := _JS_PATH_LINE.match(lines[number]))
        ):
            route = (m[1], path[1], number + 1, lines[number])
        if route:
            verb, path, at_line, text = route
            method = "ANY" if verb == "all" else verb.upper()
            key = _endpoint_key(service, method, path)
            scan.smap.node(
                key,
                "endpoint",
                f"{method} {path}",
                service,
                scan.at(at_line, text),
                method=method,
                path=path,
                framework="Express-style router",
            )
            scan.declared.append(key)
        for spec in _JS_IMPORT.findall(line):
            package = _package(spec)
            at = scan.at(number, line)
            if package == "@prisma/client":
                db = PRISMA.get(profile.prisma_provider or "", "Database (Prisma)")
                _use_datastore(scan, db, at, via="Prisma")
            elif package.startswith("@aws-sdk/"):
                _use_external(scan, "AWS", at, via=package)
            elif package in JS_PACKAGES:
                kind, name = JS_PACKAGES[package]
                (_use_datastore if kind == "datastore" else _use_external)(
                    scan, name, at, via=package
                )
        for m in _JS_FETCH.finditer(line):
            window = " ".join(lines[number - 1 : number + 4])
            options = window[m.end() :]
            if (cut := options.find("fetch(")) >= 0:
                options = options[:cut]  # stop at the next call
            method_match = _FETCH_METHOD.search(options)
            method = method_match[1].upper() if method_match else "GET"
            _call(scan, method, m[2], scan.at(number, line), number)
        for m in _JS_AXIOS.finditer(line):
            _call(scan, m[1].upper(), m[3], scan.at(number, line), number)
        if _JS_CORS.search(line):
            window = " ".join(lines[number - 1 : number + 6])
            reflect = re.search(r"origin:\s*true\b", window)
            wildcard = re.search(r"""origin:\s*['"]\*['"]""", window)
            credentials = re.search(r"credentials:\s*true\b", window)
            if reflect and credentials:
                scan.pending.append(("NET-CORS-REFLECT", scan.at(number, line)))
            elif wildcard or reflect:
                scan.pending.append(("NET-CORS-WILDCARD", scan.at(number, line)))
        if re.search(r"""Access-Control-Allow-Origin['"]\s*,\s*req\.headers\.origin""", line):
            scan.pending.append(("NET-CORS-REFLECT", scan.at(number, line)))

    if role and role[0] == "endpoint" and not handlers_found:
        # pages/api handlers export one default function that serves every method.
        key = _endpoint_key(service, "ANY", role[1])
        scan.smap.node(
            key,
            "endpoint",
            f"ANY {role[1]}",
            service,
            scan.at(1, lines[0] if lines else ""),
            method="ANY",
            path=role[1],
            framework="Next.js",
        )
        scan.declared.append(key)


def _call(scan: _FileScan, method: str, url: str, at: Location, number: int) -> None:
    if url.startswith("/"):
        path = re.sub(r"\$\{[^}]*\}", ":param", url.split("?", 1)[0])
        scan.calls.append(ClientCall(method, path, at))
    else:
        _outbound_url(scan, method, url, at, number)


def _scan_py(scan: _FileScan, lines: list[str]) -> None:
    service = scan.service.name
    is_urls = PurePosixPath(scan.file.path).name == "urls.py"
    for number, line in enumerate(lines, 1):
        if m := _PY_ROUTE.match(line):
            if m[1] in ("route", "api_route"):
                listed = _PY_ROUTE_METHODS.search(" ".join(lines[number - 1 : number + 2]))
                methods = re.findall(r"\w+", listed[1].upper()) if listed else ["GET"]
            else:
                methods = [m[1].upper()]
            path = m[2] or "/"
            for method in methods:
                key = _endpoint_key(service, method, path)
                scan.smap.node(
                    key,
                    "endpoint",
                    f"{method} {path}",
                    service,
                    scan.at(number, line),
                    method=method,
                    path=path,
                )
                scan.declared.append(key)
        if is_urls and (m := _DJANGO_PATH.search(line)):
            path = "/" + m[1].lstrip("^").rstrip("$")
            key = _endpoint_key(service, "ANY", path)
            scan.smap.node(
                key,
                "endpoint",
                f"ANY {path}",
                service,
                scan.at(number, line),
                method="ANY",
                path=path,
                framework="Django",
            )
            scan.declared.append(key)
        if m := _PY_IMPORT.match(line):
            module = (m[1] or m[2]).split(".")[0]
            if module in PY_MODULES:
                kind, name = PY_MODULES[module]
                at = scan.at(number, line)
                (_use_datastore if kind == "datastore" else _use_external)(
                    scan, name, at, via=module
                )
        for m in _PY_HTTP.finditer(line):
            _outbound_url(scan, m[1].upper(), m[3], scan.at(number, line), number)
        engine = "create_engine(" in line or "from_url(" in line
        if engine and (m := _DB_URL.search(line)) and m[1] in URL_DB_SCHEMES:
            _use_datastore(scan, URL_DB_SCHEMES[m[1]], scan.at(number, line), via="URL")
        if "CORSMiddleware" in line and "import" not in line:
            window = " ".join(lines[number - 1 : number + 8])
            wildcard = re.search(r"""allow_origins\s*=\s*\[\s*['"]\*['"]\s*\]""", window)
            credentials = re.search(r"allow_credentials\s*=\s*True", window)
            regex_any = re.search(r"""allow_origin_regex\s*=\s*r?['"]\.\*['"]""", window)
            if (wildcard or regex_any) and credentials:
                # Starlette echoes the caller's origin for credentialed requests in this case.
                scan.pending.append(("NET-CORS-REFLECT", scan.at(number, line)))
            elif wildcard:
                scan.pending.append(("NET-CORS-WILDCARD", scan.at(number, line)))


def scan_files(smap: SourceMap, profile: Profile, source: str, files: list[SourceFile]) -> None:
    for file in files:
        suffix = PurePosixPath(file.path).suffix.lower()
        if suffix not in JS and suffix not in PY:
            continue
        if _TEST_PATH.search(file.path):
            smap.test_files_skipped += 1
            continue
        smap.files_scanned += 1
        scan = _FileScan(smap, profile.service_for(file.path), source, file)
        lines = file.text.splitlines()
        if suffix in JS:
            _scan_js(scan, lines, profile)
        else:
            _scan_py(scan, lines)
        scan.finish()


def link_client_calls(smap: SourceMap) -> None:
    """Connect calls to relative paths with the endpoints that serve them."""
    endpoints = [n for n in smap.nodes.values() if n.kind == "endpoint"]
    patterns = [(n, _route_pattern(n.detail["path"])) for n in endpoints]
    for call in smap.client_calls:
        matches = [n for n, p in patterns if p.fullmatch(call.path.rstrip("/") or "/")]
        exact = [n for n in matches if n.detail["method"] in (call.method, "ANY")]
        if exact:
            for node in exact:
                smap.edge(call.caller, node.key, "calls", call.location, method=call.method)
        else:
            smap.issue(
                "NET-UNMATCHED-CALL",
                call.caller,
                call.location,
                method=call.method,
                path=call.path,
                same_path_methods=sorted({n.detail["method"] for n in matches}),
            )
