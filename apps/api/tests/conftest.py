"""Tests run against real PostgreSQL: an embedded server, or VIBE_TEST_DATABASE_URL if set.

Each pytest-xdist worker has its own database. Tests do not clean up after themselves; each one
registers its own users, which also exercises tenant isolation.
"""

import base64
import io
import itertools
import os
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path

os.environ.update(
    VIBE_ENVIRONMENT="test",
    VIBE_DATABASE_URL="set-by-fixture",
    VIBE_STORAGE_ROOT=tempfile.mkdtemp(prefix="vibe-test-objects-"),
    VIBE_ARGON2_TIME_COST="1",
    VIBE_ARGON2_MEMORY_KIB="1024",
    VIBE_MAIL_DRIVER="folder",
    VIBE_MAIL_FOLDER=tempfile.mkdtemp(prefix="vibe-test-mail-"),
    VIBE_ENCRYPTION_KEYS="test:" + base64.b64encode(b"k" * 32).decode(),
)

import psycopg
import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from vibe_audit.core.database import get_engine
from vibe_audit.core.settings import get_settings
from vibe_audit.dev import migrate

PASSWORD = "correct horse battery"


@pytest.fixture(scope="session")
def database(tmp_path_factory, worker_id):
    server = None
    admin_url = os.environ.get("VIBE_TEST_DATABASE_URL")
    if not admin_url:
        import pixeltable_pgserver

        # Workers share one server; the package counts its users and stops it after the last one.
        shared = tmp_path_factory.getbasetemp()
        shared = shared.parent if worker_id != "master" else shared
        server = pixeltable_pgserver.get_server(shared / "postgres", cleanup_mode="stop")
        admin_url = server.get_uri()

    name = f"vibe_test_{worker_id}"
    with psycopg.connect(admin_url, autocommit=True) as connection:
        connection.execute(f"drop database if exists {name} with (force)")
        connection.execute(f"create database {name}")
    url = admin_url.rsplit("/", 1)[0] + f"/{name}"
    migrate(url)
    os.environ["VIBE_DATABASE_URL"] = url
    get_settings.cache_clear()
    yield url
    get_engine().dispose()
    if server:
        server.cleanup()


@pytest.fixture(scope="session")
def app(database):
    from vibe_audit.applications.routes import get_probers
    from vibe_audit.main import create_app

    app = create_app()
    # No test reaches the internet: host checks fail as if the site were down.
    app.dependency_overrides[get_probers] = lambda: offline_probers
    return app


def offline_probers(scope):
    import httpx

    from vibe_audit.net.guarded import Prober, guarded_client

    def down(request):
        raise httpx.ConnectError("offline in tests")

    client, backend = guarded_client(scope)
    client._transport = httpx.MockTransport(down)
    return Prober(client, backend, min_interval=0)


@pytest.fixture
def db(database):
    with Session(get_engine(), expire_on_commit=False) as session:
        yield session


_ips = itertools.count(1)


class Api:
    """A browser-like client with its own address and cookies."""

    def __init__(self, app):
        n = next(_ips)
        self.http = TestClient(
            app,
            base_url="http://localhost:3000",
            headers={"Origin": "http://localhost:3000"},
            client=(f"10.0.{n // 256}.{n % 256}", 5000),
        )
        self.email = f"user-{uuid.uuid4().hex[:12]}@example.com"

    def __getattr__(self, name):
        method = getattr(self.http, name)
        return lambda path, **kw: method(f"/api/v1{path}", **kw)

    def register(self):
        body = {"email": self.email, "display_name": "Dev", "password": PASSWORD}
        response = self.post("/auth/register", json=body)
        assert response.status_code == 201, response.text
        return self

    def create_app(self, **overrides):
        body = {"name": "Shop", "description": "Sells things"} | overrides
        response = self.post("/applications", json=body)
        assert response.status_code == 201, response.text
        return response.json()

    def upload(self, application_id, data, kind="archive", name="code.zip"):
        return self.post(
            f"/applications/{application_id}/sources/upload",
            data={"kind": kind},
            files={"file": (name, data)},
        )


@pytest.fixture
def client(app):
    return lambda: Api(app)


@pytest.fixture
def user(client):
    return client().register()


@pytest.fixture
def stored_files():
    root = Path(os.environ["VIBE_STORAGE_ROOT"])
    return lambda: {p.name for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def mailbox():
    """The messages sent to an address, oldest first."""
    from email import message_from_bytes, policy

    def read(address):
        paths = sorted(
            Path(os.environ["VIBE_MAIL_FOLDER"]).glob("*.eml"), key=lambda p: p.stat().st_mtime_ns
        )
        messages = [message_from_bytes(p.read_bytes(), policy=policy.default) for p in paths]
        return [m for m in messages if m["To"] == address]

    return read


@contextmanager
def serve(app):
    """The address of a real server, for what a test client cannot show."""
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    running = uvicorn.Server(config)
    thread = threading.Thread(target=running.run)
    thread.start()
    while not running.started:
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{running.servers[0].sockets[0].getsockname()[1]}"
    finally:
        running.should_exit = True
        thread.join()


@pytest.fixture
def server(app):
    with serve(app) as address:
        yield address


class FakeProvider:
    """Stands in for a language model. Records what it was sent."""

    name = "fake"

    def __init__(self, text=None, *, refused=False, error=None, model="claude-opus-5-5"):
        self.text, self.refused, self.error, self.model = text, refused, error, model
        self.calls: list[dict] = []

    def send(self, **request):
        from vibe_audit.llm.gateway import Reply

        self.calls.append(request)
        if self.error:
            raise self.error
        return Reply(self.model, self.text, 1200, 300, refused=self.refused)


def no_network():
    raise AssertionError("this test must not reach GitHub")


def no_probes(scope):
    raise AssertionError(f"this test must not probe {scope}")


def no_browser(base_url):
    raise RuntimeError(f"no browser in this test ({base_url})")


def real_browser(**overrides):
    """A real Chromium (or installed Chrome), allowed to reach loopback test servers."""
    from vibe_audit.analysis.browser import Runner

    options = {"allow_loopback": True, "step_timeout_ms": 4000, "journey_seconds": 30, **overrides}
    return lambda base_url: Runner(base_url, **options)


def fake_osv(advisories: dict, seen: list | None = None):
    """OSV stand-in. advisories maps 'name@version' to a list of advisory dicts."""
    import httpx

    by_id = {a["id"]: a for items in advisories.values() for a in items}

    def handler(request):
        if seen is not None:
            seen.append(request.url.path)
        if request.url.path == "/v1/querybatch":
            import json

            queries = json.loads(request.content)["queries"]
            results = []
            for q in queries:
                found = advisories.get(f"{q['package']['name']}@{q['version']}", [])
                results.append({"vulns": [{"id": a["id"]} for a in found]} if found else {})
            return httpx.Response(200, json={"results": results})
        vuln_id = request.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, json=by_id[vuln_id])

    return lambda: httpx.Client(transport=httpx.MockTransport(handler), base_url="https://osv.test")


@pytest.fixture
def run_audit(database):
    """Run an audit's pipeline now, in this process, with fakes for the outside world."""
    from uuid import UUID

    from vibe_audit.audits.pipeline import Pipeline
    from vibe_audit.llm.gateway import Gateway
    from vibe_audit.storage.objects import get_object_store

    def run(
        audit_id,
        *,
        provider=None,
        github=no_network,
        osv=None,
        probers=no_probes,
        browsers=no_browser,
        **settings_overrides,
    ):
        settings = get_settings().model_copy(update=settings_overrides)
        with Session(get_engine(), expire_on_commit=False) as db:
            Pipeline(
                db,
                UUID(str(audit_id)),
                settings=settings,
                store=get_object_store(),
                gateway=Gateway(provider, settings),
                github=github,
                osv=osv or fake_osv({}),
                probers=probers,
                browsers=browsers,
            ).run()

    return run


@pytest.fixture
def run_builder(database):
    """Run a builder project's pending step now, in this process, with a stand-in model."""
    from uuid import UUID

    from vibe_audit.builder.runner import Step
    from vibe_audit.llm.gateway import Gateway
    from vibe_audit.storage.objects import get_object_store

    def run(project_id, *, provider=None, **settings_overrides):
        settings = get_settings().model_copy(update=settings_overrides)
        with Session(get_engine(), expire_on_commit=False) as db:
            Step(
                db,
                UUID(str(project_id)),
                settings=settings,
                store=get_object_store(),
                gateway=Gateway(provider, settings),
            ).run()

    return run


def make_zip(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()
