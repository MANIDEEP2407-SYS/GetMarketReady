"""Fixture applications for the Security agent: one with planted problems, one without.

Fake credentials are assembled at runtime so that no token-shaped string sits in the repository.
"""

import http.server
import json
import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from conftest import make_zip
from vibe_audit.applications.models import HostVerification, Source, TestAuthorization
from vibe_audit.core.settings import get_settings
from vibe_audit.net.guarded import make_prober

FAKE_STRIPE = "sk_" + "live_" + "a1B2c3D4" * 3
FAKE_AWS = "AKIA" + "Z7Q4" * 4

VULNERABLE = {
    "server/db.js": (
        "const db = require('./pool');\n"
        "module.exports.byId = (req) =>\n"
        "  db.query(`SELECT * FROM users WHERE id = ${req.params.id}`);\n"
    ),
    "server/convert.js": (
        "const { exec } = require('child_process');\n"
        "module.exports = (req) => exec(`convert ${req.query.file} out.png`);\n"
    ),
    "server/calc.js": "module.exports = (req) => eval(req.body.expression);\n",
    "server/config.js": f'module.exports = {{ stripeKey: "{FAKE_STRIPE}" }};\n',
    "server/client.js": (
        "const https = require('https');\n"
        "module.exports = https.Agent({ rejectUnauthorized: false });\n"
    ),
    "server/auth.js": (
        "const jwt = require('jsonwebtoken');\n"
        "module.exports = (t, k) => jwt.verify(t, k, { algorithms: ['none', 'HS256'] });\n"
    ),
    "web/Comment.tsx": (
        "export function Comment({ body }: { body: string }) {\n"
        "  return <div dangerouslySetInnerHTML={{ __html: body }} />;\n"
        "}\n"
    ),
    "api/app.py": (
        "import hashlib\n"  # noqa: S608 - the planted flaws below
        "import subprocess\n\n"
        "import requests\n"
        "from flask import Flask\n\n"
        "app = Flask(__name__)\n"
        f'AWS_KEY = "{FAKE_AWS}"\n\n\n'
        "def order(cursor, order_id):\n"
        '    cursor.execute(f"SELECT * FROM orders WHERE id = {order_id}")\n\n\n'
        "def store(password):\n"
        "    return hashlib.md5(password.encode()).hexdigest()\n\n\n"
        "def fetch(url):\n"
        "    return requests.get(url, verify=False)\n\n\n"
        "def thumbnail(name):\n"
        '    subprocess.run(f"convert {name} thumb.png", shell=True)\n\n\n'
        'if __name__ == "__main__":\n'
        "    app.run(debug=True)\n"
    ),
    "api/requirements.txt": "flask==3.0.0\ndjango==3.2.0\nrequests\n",
    "server/package-lock.json": json.dumps(
        {
            "name": "server",
            "lockfileVersion": 3,
            "packages": {
                "": {"name": "server"},
                "node_modules/lodash": {"version": "4.17.15"},
                "node_modules/jest": {"version": "29.0.0", "dev": True},
            },
        },
        indent=2,
    ),
    ".env": "DATABASE_URL=postgres://app:secret@db/app\n",
    # Test code is checked for secrets only; this must not produce a pattern finding.
    "server/__tests__/calc.test.js": "test('x', () => eval(input));\n",
}

# rule, path
EXPECTED_STATIC = {
    ("SEC-SQL-INJECTION", "server/db.js"),
    ("SEC-COMMAND-INJECTION", "server/convert.js"),
    ("SEC-CODE-EVAL", "server/calc.js"),
    ("SEC-SECRET-TOKEN", "server/config.js"),
    ("SEC-TLS-VERIFY-OFF", "server/client.js"),
    ("SEC-JWT-UNVERIFIED", "server/auth.js"),
    ("SEC-RAW-HTML", "web/Comment.tsx"),
    ("SEC-SECRET-TOKEN", "api/app.py"),
    ("SEC-SQL-INJECTION", "api/app.py"),
    ("SEC-WEAK-PASSWORD-HASH", "api/app.py"),
    ("SEC-TLS-VERIFY-OFF", "api/app.py"),
    ("SEC-COMMAND-INJECTION", "api/app.py"),
    ("SEC-DEBUG-MODE", "api/app.py"),
    ("SEC-CREDENTIAL-FILE", ".env"),
}

ADVISORIES = {
    "lodash@4.17.15": [
        {
            "id": "GHSA-p6mc-m468-83gw",
            "summary": "Prototype pollution in lodash",
            "aliases": ["CVE-2020-8203"],
            "database_specific": {"severity": "HIGH"},
            "affected": [
                {
                    "package": {"name": "lodash", "ecosystem": "npm"},
                    "ranges": [
                        {"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "4.17.19"}]}
                    ],
                }
            ],
        }
    ],
    "jest@29.0.0": [
        {
            "id": "GHSA-test-dev-only",
            "summary": "A development tool advisory",
            "database_specific": {"severity": "HIGH"},
            "affected": [],
        }
    ],
    "django@3.2.0": [
        {
            "id": "GHSA-django-0001",
            "summary": "SQL injection in a Django helper",
            "database_specific": {"severity": "MODERATE"},
            "affected": [
                {
                    "package": {"name": "Django", "ecosystem": "PyPI"},
                    "ranges": [{"type": "ECOSYSTEM", "events": [{"fixed": "3.2.25"}]}],
                }
            ],
        }
    ],
}

CLEAN = {
    "server/db.js": (
        "const db = require('./pool');\n"
        "module.exports.byId = (req) => db.query('SELECT * FROM users WHERE id = $1', "
        "[req.params.id]);\n"
    ),
    "server/convert.js": (
        "const { execFile } = require('child_process');\n"
        "module.exports = (name) => execFile('convert', [name, 'out.png']);\n"
    ),
    "server/config.js": "module.exports = { stripeKey: process.env.STRIPE_KEY };\n",
    "web/Comment.tsx": (
        "export function Comment({ body }: { body: string }) {\n  return <p>{body}</p>;\n}\n"
    ),
    "api/app.py": (
        "import os\n\nfrom flask import Flask\n\napp = Flask(__name__)\n"
        'PASSWORD = os.environ["DB_PASSWORD"]\n\n\n'
        "def order(cursor, order_id):\n"
        '    cursor.execute("SELECT * FROM orders WHERE id = %s", (order_id,))\n\n\n'
        'if __name__ == "__main__":\n'
        '    app.run(debug=os.environ.get("DEBUG") == "1")\n'
    ),
    "api/requirements.txt": "flask==3.1.1\n",
    "server/package-lock.json": json.dumps(
        {"lockfileVersion": 3, "packages": {"node_modules/lodash": {"version": "4.17.21"}}}
    ),
    ".env.example": "STRIPE_KEY=\n",
}


def app_zip(files: dict[str, str], wrap: str = "app-main/") -> bytes:
    return make_zip({wrap + name: text.encode() for name, text in files.items()})


# --- a local web server for passive checks ----------------------------------------------------


def _handler(mode: str, token: str | None, redirect_to: str | None):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version, sys_version = "shop", ""  # the default names Python's version

        def log_message(self, *args):
            pass

        def _send(self, status: int, body: bytes, headers: dict[str, str]):
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            self.server.requests.append((self.command, self.path))
            if self.path == "/.well-known/vibe-audit.txt" and token:
                return self._send(200, f"vibe-audit-verification={token}\n".encode(), {})
            if mode == "insecure":
                if self.path == "/.git/HEAD":
                    return self._send(200, b"ref: refs/heads/main\n", {})
                if self.path == "/.env":
                    return self._send(
                        200, b"DB_PASSWORD=x\nAPI_KEY=y\n", {"Content-Type": "text/plain"}
                    )
                if self.path == "/" and redirect_to:
                    return self._send(302, b"", {"Location": redirect_to})
                headers = {
                    "Content-Type": "text/html",
                    "Set-Cookie": "session=abc; Path=/",
                    "Server": "Apache/2.4.1",
                }
                origin = self.headers.get("Origin")
                if origin:
                    headers["Access-Control-Allow-Origin"] = origin
                    headers["Access-Control-Allow-Credentials"] = "true"
                return self._send(200, b"<html>shop</html>", headers)
            if self.path == "/":
                return self._send(
                    200,
                    b"<html>shop</html>",
                    {
                        "Content-Type": "text/html",
                        "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
                        "X-Content-Type-Options": "nosniff",
                        "Set-Cookie": "session=abc; Path=/; HttpOnly; SameSite=Lax",
                    },
                )
            return self._send(404, b"not found", {"X-Content-Type-Options": "nosniff"})

    return Handler


@contextmanager
def site(mode: str = "insecure", *, token: str | None = None, redirect_to: str | None = None):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _handler(mode, token, redirect_to))
    server.requests = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


# --- an authorized, verified loopback host ----------------------------------------------------


def loopback_settings(**extra):
    return get_settings().model_copy(
        update={"probe_allow_loopback": True, "probe_min_interval_seconds": 0, **extra}
    )


def live_app(user, db, url, *, authorize=True, verify=True, token="t0ken"):
    """An application whose URL source points at a local server. The API refuses loopback URLs,
    so the rows are written directly, as an authorized and verified host would have them."""
    app_id = user.create_app()["id"]
    workspace_id = uuid.UUID(user.get("/auth/me").json()["workspace_id"])
    application_id = uuid.UUID(app_id)
    db.add(
        Source(
            workspace_id=workspace_id,
            application_id=application_id,
            kind="url",
            label=url,
            locator=url,
            facts={"host": "127.0.0.1"},
        )
    )
    now = datetime.now(UTC)
    if authorize:
        db.add(
            TestAuthorization(
                workspace_id=workspace_id,
                application_id=application_id,
                target_host="127.0.0.1",
                statement_version="test",
                statement="test",
                granted_by_email=user.email,
                granted_at=now,
                expires_at=now + timedelta(days=1),
            )
        )
    if verify:
        db.add(
            HostVerification(
                workspace_id=workspace_id,
                application_id=application_id,
                host="127.0.0.1",
                token=token,
                verified_at=now,
            )
        )
    db.commit()
    return app_id


def probers_for(settings):
    return lambda scope: make_prober(scope, settings)
