import threading
import time
from collections import Counter

import httpx
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi import BackgroundTasks, FastAPI
from sqlalchemy import text

from conftest import serve
from vibe_audit.core.database import get_engine
from vibe_audit.core.registry import metadata
from vibe_audit.core.settings import get_settings
from vibe_audit.identity.access import Db


def test_migrations_match_the_models(database):
    with get_engine().connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), metadata) == []


def test_health_and_headers(client):
    response = client().get("/health")
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_only_finished_milestones_are_advertised_as_available(client):
    capabilities = client().get("/capabilities").json()
    available = {c["milestone"] for c in capabilities if c["status"] == "available"}
    assert available == {1, 2, 3, 4, 5, 6, 7, 8, 9}
    assert all(c["milestone"] >= 2 for c in capabilities if c["status"] == "planned")
    planned = {c["id"] for c in capabilities if c["status"] == "planned"}
    assert {"sandbox", "local_agent", "git.app", "git.review", "builder.run", "git.fix"} <= planned
    done = {
        "agent.security",
        "agent.functional",
        "agent.product",
        "chief",
        "report",
        "builder",
        "loop",
        "git.ci",
    }
    assert not done & planned


def test_many_requests_at_once_do_not_block_each_other(user, server):
    """A request keeps its connection between steps, and each step needs a thread. If requests may
    wait for a connection while occupying a thread, those that have one can never finish."""
    cookies = {c.name: c.value for c in user.http.cookies.jar}
    statuses, visitors = [], 90
    barrier = threading.Barrier(visitors)

    def visit():
        with httpx.Client(base_url=server, cookies=cookies, timeout=15) as client:
            barrier.wait()
            for _ in range(4):
                try:
                    statuses.append(client.get("/api/v1/workspace").status_code)
                except httpx.HTTPError as error:
                    statuses.append(type(error).__name__)
                    return

    threads = [threading.Thread(target=visit) for _ in range(visitors)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert Counter(statuses) == {200: visitors * 4}


def test_work_after_the_response_does_not_hold_a_connection(database):
    """Mail is sent after the response. A slow mail server must not use up the database."""
    app, release, started = FastAPI(), threading.Event(), []

    @app.get("/mail")
    def mail(db: Db, tasks: BackgroundTasks):
        db.execute(text("select 1"))
        tasks.add_task(lambda: (started.append(1), release.wait(20)))

    @app.get("/read")
    def read(db: Db):
        return db.scalar(text("select 1"))

    places = get_settings().database_pool_size
    with serve(app) as address, httpx.Client(base_url=address, timeout=5) as client:
        try:
            for _ in range(places):
                # A connection each: the next request on the same one would wait for the mail.
                assert httpx.get(f"{address}/mail", timeout=5).status_code == 200
            deadline = time.monotonic() + 5
            while len(started) < places and time.monotonic() < deadline:
                time.sleep(0.02)
            assert len(started) == places
            assert client.get("/read").json() == 1
        finally:
            release.set()
