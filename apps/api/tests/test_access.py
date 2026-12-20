"""Tenant isolation and roles."""

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from conftest import make_zip
from vibe_audit.applications.models import Application, Source
from vibe_audit.identity.access import Permission
from vibe_audit.identity.models import Membership, User


def requests_for(app_id, source_id, auth_id, version):
    """Every route that takes an application ID, with a body that is otherwise valid."""
    base = f"/applications/{app_id}"
    edit, consent = Permission.EDIT, Permission.AUTHORIZE_TESTING
    details = {"json": {"name": "Taken over", "description": "x"}}
    url = {"json": {"url": "https://a.example.com"}}
    repo = {"json": {"repository": "octo/repo"}}
    archive = {
        "data": {"kind": "archive"},
        "files": {"file": ("a.zip", make_zip({"a.py": b"1"}))},
    }
    grant = {
        "json": {
            "target_host": "shop.example.com",
            "statement_version": version,
            "accepted": True,
        }
    }
    return {
        "get": ("GET", base, {}, Permission.VIEW),
        "update": ("PUT", base, details, edit),
        "add url": ("POST", f"{base}/sources/url", url, edit),
        "add github": ("POST", f"{base}/sources/github", repo, edit),
        "upload": ("POST", f"{base}/sources/upload", archive, edit),
        "authorize": ("POST", f"{base}/authorizations", grant, consent),
        "revoke": ("POST", f"{base}/authorizations/{auth_id}/revoke", {}, consent),
        "delete source": ("DELETE", f"{base}/sources/{source_id}", {}, edit),
        "delete": ("DELETE", base, {}, Permission.DELETE),
    }


@pytest.fixture
def target(user):
    """An application with a source and consent, plus the requests that act on it."""
    app_id = user.create_app()["id"]
    source = user.post(
        f"/applications/{app_id}/sources/url", json={"url": "https://shop.example.com"}
    ).json()
    version = user.get("/applications/authorization-statement").json()["version"]
    grant = {"target_host": "shop.example.com", "statement_version": version, "accepted": True}
    consent = user.post(f"/applications/{app_id}/authorizations", json=grant).json()
    return app_id, requests_for(app_id, source["id"], consent["id"], version)


def send(api, request):
    method, path, kwargs, _ = request
    return getattr(api, method.lower())(path, **kwargs)


def test_every_application_route_is_covered(app):
    """Fails when a route is added without being listed in requests_for."""
    placeholders = ("{application_id}", "{source_id}", "{authorization_id}", "v")
    listed = {(method, path) for method, path, _, _ in requests_for(*placeholders).values()}
    actual = {
        (method.upper(), path.removeprefix("/api/v1"))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if "{application_id}" in path
    }
    assert actual == listed


def test_outsiders_get_404_everywhere_and_change_nothing(user, target, client):
    app_id, requests = target
    before = user.get(f"/applications/{app_id}").json()
    outsider = client().register()
    for name, request in requests.items():
        assert send(outsider, request).status_code == 404, name
    assert user.get(f"/applications/{app_id}").json() == before
    assert outsider.get("/applications").json() == []


def test_signed_out_requests_get_401_everywhere(target, client):
    anonymous = client()
    for name, request in target[1].items():
        assert send(anonymous, request).status_code == 401, name
    for path in ("/applications", "/activity", "/auth/me"):
        assert anonymous.get(path).status_code == 401, path


ALLOWED = {
    "viewer": {Permission.VIEW},
    "member": {Permission.VIEW, Permission.EDIT},
    "admin": set(Permission),
}


@pytest.mark.parametrize("role", ALLOWED)
def test_roles_are_enforced_on_every_route(role, user, target, client, db):
    workspace = uuid.UUID(user.get("/auth/me").json()["workspace_id"])
    colleague = client().register()
    colleague_id = db.scalar(select(User.id).where(User.email == colleague.email))
    db.add(Membership(workspace_id=workspace, user_id=colleague_id, role=role))
    db.commit()
    colleague.http.headers["X-Workspace-Id"] = str(workspace)

    for name, request in target[1].items():
        allowed = request[3] in ALLOWED[role]
        if name == "add github" and allowed:
            continue  # would call the real GitHub
        status = send(colleague, request).status_code
        if allowed:
            assert status not in (401, 403, 404), f"{role} should be able to {name}"
        else:
            assert status == 403, f"{role} should not be able to {name}"


def test_workspace_header_does_not_grant_access(user, client):
    outsider = client().register()
    outsider.http.headers["X-Workspace-Id"] = user.get("/auth/me").json()["workspace_id"]
    assert outsider.get("/applications").status_code == 404


def test_database_refuses_a_source_in_another_tenant(user, client, db):
    app_id = uuid.UUID(user.create_app()["id"])
    other = uuid.UUID(client().register().get("/auth/me").json()["workspace_id"])
    assert db.get(Application, app_id).workspace_id != other
    db.add(Source(workspace_id=other, application_id=app_id, kind="url", label="x", facts={}))
    with pytest.raises(IntegrityError):
        db.commit()


@pytest.mark.parametrize(
    "statement",
    ["update audit_events set action = 'x'", "delete from audit_events", "truncate audit_events"],
)
def test_activity_log_is_append_only(user, db, statement):
    with pytest.raises(DBAPIError, match="append-only"):
        db.execute(text(statement))


def test_activity_shows_only_own_workspace_and_pages(user, client):
    client().register().create_app(name="Not yours")
    for n in range(3):
        user.create_app(name=f"App {n}")
    first = user.get("/activity?limit=2").json()
    rest = user.get(f"/activity?limit=10&before={first['next_before']}").json()
    items = first["items"] + rest["items"]
    assert [e["detail"].get("name") for e in items] == ["App 2", "App 1", "App 0", None]
    assert rest["next_before"] is None
