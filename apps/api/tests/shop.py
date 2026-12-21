"""The sample shop under tests/fixtures/shop, packed as an upload."""

import io
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent / "fixtures" / "shop"

# Files git would ignore, so they are added here. Neither may appear in any result.
EXTRA = {
    "server/node_modules/left-pad/index.js": (
        'fetch("https://dependency-code.example.org/should-not-be-mapped");\n'
    ),
    "server/.env": "DATABASE_URL=postgres://shop:hunter2@db.internal:5432/shop\n",
}


def files() -> dict[str, str]:
    found = {
        p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8")
        for p in ROOT.rglob("*")
        if p.is_file()
    }
    return found | EXTRA


def shop_zip(wrap: str | None = "corner-shop-main/") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files().items():
            archive.writestr((wrap or "") + name, text)
    return buffer.getvalue()


def line(path: str, number: int) -> str:
    return files()[path].splitlines()[number - 1]


def find(path: str, text: str) -> int:
    """The 1-based number of the first line in path containing text."""
    for number, content in enumerate(files()[path].splitlines(), 1):
        if text in content:
            return number
    raise AssertionError(f"{text!r} not in {path}")


EXPECTED_COMPONENTS = {
    ("page", "/"),
    ("page", "/orders"),
    ("endpoint", "GET /api/orders"),
    ("endpoint", "POST /api/orders"),
    ("endpoint", "PATCH /api/orders/:id"),
    ("endpoint", "GET /health"),
    ("endpoint", "POST /payments/webhook"),
    ("endpoint", "GET /reports/{report_id}"),
    ("service", "shop-web"),
    ("service", "shop-api"),
    ("datastore", "PostgreSQL"),
    ("datastore", "Redis"),
    ("external", "Stripe"),
    ("external", "rates.legacy-partner.com"),
    ("external", "Slack"),
}

EXPECTED_EDGES = {
    ("/orders", "GET /api/orders", "calls"),
    ("/orders", "PATCH /api/orders/:id", "calls"),
    ("shop-web", "PostgreSQL", "uses"),
    ("PATCH /api/orders/:id", "Stripe", "calls_external"),
    ("shop-api", "PostgreSQL", "uses"),
    ("shop-api", "rates.legacy-partner.com", "calls_external"),
    ("GET /reports/{report_id}", "Redis", "uses"),
    ("GET /reports/{report_id}", "Slack", "calls_external"),
}

EXPECTED_FINDINGS = {
    ("NET-CORS-REFLECT", "shop-api"),
    ("NET-PLAINTEXT-HTTP", "rates.legacy-partner.com"),
    ("NET-CORS-WILDCARD", "GET /reports/{report_id}"),
    ("NET-UNMATCHED-CALL", "/orders"),
}
