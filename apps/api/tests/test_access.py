"""Tenant isolation and roles."""

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from conftest import make_zip
from vibe_audit.applications.models import Application, Source
from vibe_audit.identity.access import Permission
from vibe_audit.identity.models import Membership, User


def requests_for(
    app_id, source_id, auth_id, version, verification_id, journey_id, token_id, audit_id=None
):
    """Every route that takes an application ID, with a body that is otherwise valid."""
    base = f"/applications/{app_id}"
    edit, consent = Permission.EDIT, Permission.AUTHORIZE_TESTING
    manage = Permission.MANAGE_MEMBERS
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
    journey = {"json": {"name": "Taken over", "script": 'go to /\nexpect text "x"'}}
    # An unfinished audit: an allowed caller gets 409, which still proves access.
    cycle = {
        "json": {"audit_id": str(audit_id or uuid.uuid4()), "finding_ids": [str(uuid.uuid4())]}
    }
    return {
        "get": ("GET", base, {}, Permission.VIEW),
        "update": ("PUT", base, details, edit),
        "add url": ("POST", f"{base}/sources/url", url, edit),
        "add github": ("POST", f"{base}/sources/github", repo, edit),
        "upload": ("POST", f"{base}/sources/upload", archive, edit),
        "start audit": ("POST", f"{base}/audits", {}, edit),
        "list audits": ("GET", f"{base}/audits", {}, Permission.VIEW),
        "start cycle": ("POST", f"{base}/cycles", cycle, edit),
        "list cycles": ("GET", f"{base}/cycles", {}, Permission.VIEW),
        "authorize": ("POST", f"{base}/authorizations", grant, consent),
        "revoke": ("POST", f"{base}/authorizations/{auth_id}/revoke", {}, consent),
        "verify host": (
            "POST",
            f"{base}/verifications",
            {"json": {"target_host": "shop.example.com"}},
            consent,
        ),
        "check host": ("POST", f"{base}/verifications/{verification_id}/check", {}, consent),
        "add journey": ("POST", f"{base}/journeys", journey, edit),
        "edit journey": ("PUT", f"{base}/journeys/{journey_id}", journey, edit),
        "approve journey": ("POST", f"{base}/journeys/{journey_id}/approve", {}, edit),
        "delete journey": ("DELETE", f"{base}/journeys/{journey_id}", {}, edit),
        "ci overview": ("GET", f"{base}/ci", {}, Permission.VIEW),
        "create ci token": ("POST", f"{base}/ci/tokens", {"json": {"name": "Taken"}}, manage),
        "revoke ci token": ("DELETE", f"{base}/ci/tokens/{token_id}", {}, manage),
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
    verification = user.post(
        f"/applications/{app_id}/verifications", json={"target_host": "shop.example.com"}
    ).json()
    journey = user.post(
        f"/applications/{app_id}/journeys", json={"name": "Home", "script": "go to /"}
    ).json()
    token = user.post(f"/applications/{app_id}/ci/tokens", json={"name": "Build"}).json()
    audit = user.post(f"/applications/{app_id}/audits").json()
    return app_id, requests_for(
        app_id,
        source["id"],
        consent["id"],
        version,
        verification["id"],
        journey["id"],
        token["id"],
        audit["id"],
    )


def send(api, request):
    method, path, kwargs, _ = request
    return getattr(api, method.lower())(path, **kwargs)


def test_every_application_route_is_covered(app):
    """Fails when a route is added without being listed in requests_for."""
    placeholders = (
        "{application_id}",
        "{source_id}",
        "{authorization_id}",
        "v",
        "{verification_id}",
        "{journey_id}",
        "{token_id}",
    )
    listed = {(method, path) for method, path, _, _ in requests_for(*placeholders).values()}
    actual = {
        (method.upper(), path.removeprefix("/api/v1"))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if "{application_id}" in path
    }
    assert actual == listed


def audit_requests(
    audit_id, evidence_id, name="trace", feature_id="{feature_id}", other_id="{other_id}"
):
    """Every route that takes an audit ID."""
    base = f"/audits/{audit_id}"
    return {
        "get": ("GET", base, {}, Permission.VIEW),
        "map": ("GET", f"{base}/map", {}, Permission.VIEW),
        "findings": ("GET", f"{base}/findings", {}, Permission.VIEW),
        "evidence": ("GET", f"{base}/evidence/{evidence_id}", {}, Permission.VIEW),
        "evidence file": (
            "GET",
            f"{base}/evidence/{evidence_id}/files/{name}",
            {},
            Permission.VIEW,
        ),
        "tests": ("GET", f"{base}/tests", {}, Permission.VIEW),
        "pages": ("GET", f"{base}/pages", {}, Permission.VIEW),
        "features": ("GET", f"{base}/features", {}, Permission.VIEW),
        "decide": (
            "POST",
            f"{base}/features/{feature_id}/decision",
            {"json": {"decision": "keep"}},
            Permission.EDIT,
        ),
        "requirements": ("GET", f"{base}/requirements", {}, Permission.VIEW),
        "report": ("GET", f"{base}/report", {}, Permission.VIEW),
        "report pdf": ("GET", f"{base}/report.pdf", {}, Permission.VIEW),
        # Comparing an audit with itself is refused (409), which still proves access.
        "compare": ("GET", f"{base}/compare/{other_id}", {}, Permission.VIEW),
        "cancel": ("POST", f"{base}/cancel", {}, Permission.EDIT),
    }


@pytest.fixture
def audit_target(user, run_audit, db):
    """A finished audit with evidence (one with a stored file), and the requests on it."""
    import io

    from vibe_audit.audits.models import EvidenceRecord, FeatureAssessmentRecord
    from vibe_audit.storage.objects import get_object_store

    app_id = user.create_app()["id"]
    user.upload(app_id, make_zip({"server.js": b'app.get("/health", ok);\n'}))
    audit_id = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(audit_id)
    evidence_id = user.get(f"/audits/{audit_id}/map").json()["components"][0]["evidence_id"]
    stored = get_object_store().put(
        f"audits/{audit_id}/evidence/{evidence_id}/trace", io.BytesIO(b"PK trace")
    )
    record = db.get(EvidenceRecord, uuid.UUID(evidence_id))
    record.files = {"trace": {"key": stored.key, "bytes": stored.size, "sha256": stored.sha256}}
    feature = FeatureAssessmentRecord(
        workspace_id=record.workspace_id,
        audit_id=record.audit_id,
        agent_run_id=record.agent_run_id,
        feature="Gift cards",
        classification="unnecessary",
        rationale="A model's opinion.",
        certainty=0.6,
        needs_user_confirmation=True,
        question="Should it stay?",
        evidence_id=record.id,
    )
    db.add(feature)
    db.commit()
    return audit_id, audit_requests(audit_id, evidence_id, feature_id=feature.id, other_id=audit_id)


def test_every_audit_route_is_covered(app):
    requests = audit_requests("{audit_id}", "{evidence_id}", "{name}")
    listed = {(m, p) for m, p, _, _ in requests.values()}
    actual = {
        (method.upper(), path.removeprefix("/api/v1"))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        # Builds have a token instead of a role; test_ci covers those.
        if "{audit_id}" in path and "/ci/" not in path
    }
    assert actual == listed


def test_outsiders_cannot_reach_audits(user, audit_target, client):
    audit_id, requests = audit_target
    outsider = client().register()
    for name, request in requests.items():
        assert send(outsider, request).status_code == 404, name
    assert outsider.get("/audits").json() == []
    assert [a["id"] for a in user.get("/audits").json()] == [audit_id]
    assert client().register().get(f"/audits/{audit_id}").status_code == 404
    assert send(client(), requests["get"]).status_code == 401


@pytest.mark.parametrize("role", ["viewer", "member"])
def test_audit_roles(role, user, audit_target, client, db):
    workspace = uuid.UUID(user.get("/auth/me").json()["workspace_id"])
    colleague = client().register()
    colleague_id = db.scalar(select(User.id).where(User.email == colleague.email))
    db.add(Membership(workspace_id=workspace, user_id=colleague_id, role=role))
    db.commit()
    colleague.http.headers["X-Workspace-Id"] = str(workspace)
    for name, request in audit_target[1].items():
        status = send(colleague, request).status_code
        if request[3] in ALLOWED[role]:
            assert status not in (401, 403, 404), f"{role} should be able to {name}"
        else:
            assert status == 403, f"{role} should not be able to {name}"


def test_evidence_of_another_audit_is_not_found(user, audit_target, run_audit):
    audit_id, _ = audit_target
    other_app = user.create_app()["id"]
    user.upload(other_app, make_zip({"server.js": b'app.get("/x", ok);\n'}))
    other = user.post(f"/applications/{other_app}/audits").json()["id"]
    run_audit(other)
    evidence = user.get(f"/audits/{other}/map").json()["components"][0]["evidence_id"]
    assert user.get(f"/audits/{audit_id}/evidence/{evidence}").status_code == 404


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


# --- Application Builder ----------------------------------------------------------------------


def builder_requests(project_id, number="1", path="server.js"):
    """Every builder route that names a project. Deleting comes last."""
    base = f"/builder/projects/{project_id}"
    version = f"{base}/versions/{number}"
    return {
        "get": ("GET", base, {}, Permission.VIEW),
        "plan again": ("POST", f"{base}/plan", {"json": {}}, Permission.EDIT),
        "approve": ("POST", f"{base}/approve", {}, Permission.EDIT),
        "change": ("POST", f"{base}/changes", {"json": {"request": "x"}}, Permission.EDIT),
        "version": ("GET", version, {}, Permission.VIEW),
        "file": ("GET", f"{version}/files/{path}", {}, Permission.VIEW),
        "archive": ("GET", f"{version}/archive", {}, Permission.VIEW),
        "restore": ("POST", f"{version}/restore", {}, Permission.EDIT),
        "audit": ("POST", f"{version}/audit", {}, Permission.EDIT),
        "delete": ("DELETE", base, {}, Permission.EDIT),
    }


WORKSPACE_BUILDER_ROUTES = {
    ("GET", "/builder/status"),
    ("GET", "/builder/projects"),
    ("POST", "/builder/projects"),
}


@pytest.fixture
def builder_target(user, run_builder):
    from builder_fixtures import built_project

    project_id = built_project(user, run_builder)
    return project_id, builder_requests(project_id)


def test_every_builder_route_is_covered(app):
    listed = {
        (m, p) for m, p, _, _ in builder_requests("{project_id}", "{number}", "{path}").values()
    }
    actual = {
        (method.upper(), path.removeprefix("/api/v1"))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if path.startswith("/api/v1/builder")
    }
    assert actual == listed | WORKSPACE_BUILDER_ROUTES


def test_outsiders_cannot_reach_builder_projects(user, builder_target, client):
    project_id, requests = builder_target
    outsider = client().register()
    for name, request in requests.items():
        assert send(outsider, request).status_code == 404, name
    assert outsider.get("/builder/projects").json() == []
    assert user.get(f"/builder/projects/{project_id}").json()["checkpoints"]
    anonymous = client()
    for name, request in requests.items():
        assert send(anonymous, request).status_code == 401, name
    for method, path in WORKSPACE_BUILDER_ROUTES:
        assert getattr(anonymous, method.lower())(path).status_code == 401, path


@pytest.mark.parametrize("role", ["viewer", "member"])
def test_builder_roles(role, user, builder_target, client, db):
    workspace = uuid.UUID(user.get("/auth/me").json()["workspace_id"])
    colleague = client().register()
    colleague_id = db.scalar(select(User.id).where(User.email == colleague.email))
    db.add(Membership(workspace_id=workspace, user_id=colleague_id, role=role))
    db.commit()
    colleague.http.headers["X-Workspace-Id"] = str(workspace)
    for name, request in builder_target[1].items():
        status = send(colleague, request).status_code
        if request[3] in ALLOWED[role]:
            assert status not in (401, 403, 404), f"{role} should be able to {name}"
        else:
            assert status == 403, f"{role} should not be able to {name}"
    created = colleague.post("/builder/projects", json={"name": "N", "prompt": "P"})
    assert created.status_code == (201 if role == "member" else 403)


# --- improvement cycles -----------------------------------------------------------------------


def cycle_requests(cycle_id):
    base = f"/cycles/{cycle_id}"
    return {
        "get": ("GET", base, {}, Permission.VIEW),
        # Not a builder app: an allowed caller gets 409 no_builder.
        "fix": ("POST", f"{base}/fix", {"json": {"request": "x"}}, Permission.EDIT),
        "reaudit": ("POST", f"{base}/reaudit", {}, Permission.EDIT),
        "cancel": ("POST", f"{base}/cancel", {}, Permission.EDIT),
    }


@pytest.fixture
def cycle_target(user, run_audit):
    app_id = user.create_app()["id"]
    user.upload(app_id, make_zip({"server.js": b"eval(req.query.x);\n"}))
    audit_id = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(audit_id)
    finding = user.get(f"/audits/{audit_id}/findings").json()[0]
    cycle = user.post(
        f"/applications/{app_id}/cycles",
        json={"audit_id": audit_id, "finding_ids": [finding["id"]]},
    ).json()
    return cycle["id"], cycle_requests(cycle["id"])


def test_every_cycle_route_is_covered(app):
    listed = {(m, p) for m, p, _, _ in cycle_requests("{cycle_id}").values()}
    actual = {
        (method.upper(), path.removeprefix("/api/v1"))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if path.startswith("/api/v1/cycles")
    }
    assert actual == listed


def test_outsiders_cannot_reach_cycles(user, cycle_target, client):
    cycle_id, requests = cycle_target
    outsider = client().register()
    for name, request in requests.items():
        assert send(outsider, request).status_code == 404, name
        assert send(client(), request).status_code == 401, name
    assert user.get(f"/cycles/{cycle_id}").json()["state"] == "open"


@pytest.mark.parametrize("role", ["viewer", "member"])
def test_cycle_roles(role, user, cycle_target, client, db):
    workspace = uuid.UUID(user.get("/auth/me").json()["workspace_id"])
    colleague = client().register()
    colleague_id = db.scalar(select(User.id).where(User.email == colleague.email))
    db.add(Membership(workspace_id=workspace, user_id=colleague_id, role=role))
    db.commit()
    colleague.http.headers["X-Workspace-Id"] = str(workspace)
    for name, request in cycle_target[1].items():
        status = send(colleague, request).status_code
        if request[3] in ALLOWED[role]:
            assert status not in (401, 403, 404), f"{role} should be able to {name}"
        else:
            assert status == 403, f"{role} should not be able to {name}"
