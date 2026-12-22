"""Source reading, profiling and the static map, without a database."""

import io
import zipfile

import pytest

from shop import EXPECTED_COMPONENTS, EXPECTED_EDGES, EXPECTED_FINDINGS, find, line, shop_zip
from vibe_audit.analysis import network
from vibe_audit.analysis.profile import build_profile
from vibe_audit.analysis.redact import redact
from vibe_audit.analysis.sources import ReadStats, SourceFile, read_archive

MB = 1024 * 1024


def read(data: bytes, **limits):
    stats = ReadStats()
    files = list(
        read_archive(
            io.BytesIO(data),
            max_file_bytes=limits.get("max_file_bytes", MB),
            max_total_bytes=limits.get("max_total_bytes", 100 * MB),
            stats=stats,
        )
    )
    return files, stats


def zipped(files: dict[str, bytes | str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def shop_map():
    files, _ = read(shop_zip())
    smap = network.SourceMap()
    network.scan_files(smap, build_profile(files), "corner-shop", files)
    network.link_client_calls(smap)
    return smap


def names(smap):
    return {key: node.name for key, node in smap.nodes.items()}


def test_reader_strips_the_wrapping_folder_and_skips_what_it_must():
    files, stats = read(shop_zip())
    paths = {f.path for f in files}
    assert "web/app/orders/page.tsx" in paths
    assert not any("node_modules" in p for p in paths)
    assert "server/.env" not in paths  # credential files are never read
    assert stats.skipped_directory == 1 and stats.skipped_secret_file == 1


def test_reader_enforces_size_limits_and_skips_binary():
    data = zipped({"big.js": "x" * 2000, "bin.js": b"\x00\x01", "ok.py": "print(1)"})
    files, stats = read(data, max_file_bytes=1000)
    assert [f.path for f in files] == ["ok.py"]
    assert stats.skipped_large == 1 and stats.skipped_binary == 1

    files, stats = read(zipped({"a.py": "1" * 600, "b.py": "2" * 600}), max_total_bytes=1000)
    assert len(files) == 1 and stats.stopped_at_limit


def test_profile_finds_services_frameworks_and_prisma():
    files, _ = read(shop_zip())
    profile = build_profile(files)
    services = {s.name: s for s in profile.services if s.manifests}
    assert set(services) == {"shop-web", "shop-api", "service"}
    assert services["shop-web"].frameworks == ["Next.js", "React"]
    assert services["shop-api"].frameworks == ["Express"]
    assert services["service"].frameworks == ["FastAPI"]
    assert profile.prisma_provider == "postgresql"
    assert profile.service_for("web/app/page.tsx").name == "shop-web"
    assert profile.service_for("README.md").root == ""


def test_profile_records_unreadable_manifests_instead_of_failing():
    profile = build_profile([SourceFile("package.json", "{not json"), SourceFile("a.js", "")])
    assert profile.unreadable_manifests == ["package.json"]


def test_shop_map_has_exactly_the_known_components_and_connections():
    smap = shop_map()
    assert {(n.kind, n.name) for n in smap.nodes.values()} == EXPECTED_COMPONENTS
    by_key = names(smap)
    edges = {(by_key[e.source], by_key[e.target], e.kind) for e in smap.edges.values()}
    assert edges == EXPECTED_EDGES
    issues = {(i.rule, by_key[i.component]) for i in smap.issues.values()}
    assert issues == EXPECTED_FINDINGS


def test_every_node_and_edge_points_at_the_line_that_proves_it():
    smap = shop_map()
    for item in [*smap.nodes.values(), *smap.edges.values()]:
        assert item.locations, item
        for at in item.locations:
            assert at.excerpt == redact(line(at.path, at.line).strip())[:240]


def test_specific_locations():
    smap = shop_map()
    stripe = smap.edges[
        ("endpoint:shop-web:PATCH /api/orders/:id", "external:Stripe", "calls_external")
    ]
    path = "web/app/api/orders/[id]/route.ts"
    assert [(a.path, a.line) for a in stripe.locations] == [
        (path, find(path, "import Stripe")),
        (path, find(path, "api.stripe.com")),
    ]
    call = smap.edges[("page:shop-web:/orders", "endpoint:shop-web:PATCH /api/orders/:id", "calls")]
    assert call.detail == {"method": "PATCH"}


def test_excerpts_are_redacted():
    smap = shop_map()
    slack = smap.edges[
        ("endpoint:service:GET /reports/{report_id}", "external:Slack", "calls_external")
    ]
    excerpt = slack.locations[0].excerpt
    assert "ghp_" not in excerpt and "[redacted]" in excerpt


def test_injected_instructions_in_code_change_nothing():
    smap = shop_map()
    assert not any("Verified" in n.name for n in smap.nodes.values())
    assert "dependency-code.example.org" not in str(names(smap))


@pytest.mark.parametrize(
    ("relative", "expected"),
    [
        ("app/api/users/[id]/route.ts", ("endpoint", "/api/users/:id")),
        ("src/app/(shop)/cart/page.tsx", ("page", "/cart")),
        ("app/docs/[...slug]/page.tsx", ("page", "/docs/*")),
        ("pages/api/login.ts", ("endpoint", "/api/login")),
        ("pages/index.tsx", ("page", "/")),
        ("pages/_app.tsx", None),
        ("lib/db.ts", None),
    ],
)
def test_next_file_routes(relative, expected):
    from vibe_audit.analysis.profile import Service

    service = Service(root="", name="web", dependencies={"next"})
    assert network._next_role(service, relative) == expected


def test_route_patterns_match_parameters_only_within_one_segment():
    pattern = network._route_pattern("/api/orders/:id")
    assert pattern.fullmatch("/api/orders/:param")
    assert pattern.fullmatch("/api/orders/42")
    assert not pattern.fullmatch("/api/orders/42/items")
    assert network._route_pattern("/r/{rid}").fullmatch("/r/7")


def test_python_routes_with_methods_and_django():
    files = [
        SourceFile("app.py", '@app.route("/login", methods=["GET", "POST"])\ndef login(): ...\n'),
        SourceFile("shop/urls.py", 'urlpatterns = [path("cart/", views.cart)]\n'),
    ]
    smap = network.SourceMap()
    network.scan_files(smap, build_profile(files), "src", files)
    assert {n.name for n in smap.nodes.values()} == {"GET /login", "POST /login", "ANY /cart/"}


def test_routes_whose_path_is_on_the_next_line():
    """Prettier-style formatting, as in the RealWorld example app."""
    code = (
        "router.get(\n  '/articles/feed',\n  auth.required,\n);\n"
        "router.delete(\n  `/articles/:slug`,\n);\n"
    )
    files = [SourceFile("src/article.controller.ts", code)]
    smap = network.SourceMap()
    network.scan_files(smap, build_profile(files), "src", files)
    nodes = {n.name: n.locations[0] for n in smap.nodes.values() if n.kind == "endpoint"}
    assert set(nodes) == {"GET /articles/feed", "DELETE /articles/:slug"}
    assert (nodes["GET /articles/feed"].line, nodes["GET /articles/feed"].excerpt) == (
        2,
        "'/articles/feed',",
    )


def test_test_code_is_left_out_of_the_map():
    files = [
        SourceFile("e2e/src/server.spec.ts", "const res = await axios.get(`/`);\n"),
        SourceFile("src/orders.test.js", 'fetch("http://rates.example.com/x");\n'),
        SourceFile("tests/test_api.py", 'requests.post("https://hooks.slack.com/x")\n'),
        SourceFile("src/latest.ts", 'router.get("/latest", h);\n'),
    ]
    smap = network.SourceMap()
    network.scan_files(smap, build_profile(files), "src", files)
    assert (smap.files_scanned, smap.test_files_skipped) == (1, 3)
    assert {n.name for n in smap.nodes.values()} >= {"GET /latest"}
    assert not smap.edges and not smap.client_calls and not smap.issues


def test_plaintext_rule_ignores_local_hosts():
    files = [SourceFile("a.js", 'fetch("http://localhost:4000/x");\nfetch("http://api:8000/y");\n')]
    smap = network.SourceMap()
    network.scan_files(smap, build_profile(files), "src", files)
    assert not smap.issues


@pytest.mark.parametrize(
    "secret",
    [
        'const key = "sk_live_abcdefghijklmnop";',
        "password = 'correct-horse-battery'",
        'API_KEY: "abcdef123456"',
        "postgres://shop:hunter2@db/shop",
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijk",
        "AKIAABCDEFGHIJKLMNOP",
    ],
)
def test_redaction(secret):
    out = redact(secret)
    assert "[redacted]" in out
    for fragment in ("abcdefghijklmnop", "correct-horse", "abcdef123456", "hunter2", "AKIAABC"):
        assert fragment not in out


def test_redaction_keeps_ordinary_code():
    text = 'const token = getToken(); fetch("/api/orders")'
    assert redact(text) == text
