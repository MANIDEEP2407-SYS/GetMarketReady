from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from vibe_audit.core.database import get_engine
from vibe_audit.core.registry import metadata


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
