"""The Application Builder: plan, approval, versions, file rules and the same audit."""

import io
import uuid
import zipfile
from decimal import Decimal

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from builder_fixtures import CHANGE, FILES, PLAN, PROMPT, BuilderProvider, built_project, generation
from vibe_audit.audits.models import ModelCall
from vibe_audit.builder import files as F
from vibe_audit.builder import runner
from vibe_audit.builder.models import BuilderCheckpoint, BuilderProject
from vibe_audit.core.settings import get_settings
from vibe_audit.jobs.models import Job


def project_of(user, project_id):
    return user.get(f"/builder/projects/{project_id}").json()


# --- acceptance -------------------------------------------------------------------------------


def test_a_description_becomes_code_only_after_the_plan_is_approved(user, run_builder, db):
    provider = BuilderProvider()
    created = user.post("/builder/projects", json={"name": "Notes", "prompt": PROMPT})
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]
    assert created.json()["state"] == "planning"

    run_builder(project_id, provider=provider)
    project = project_of(user, project_id)
    assert project["state"] == "plan_ready"
    assert project["plan"]["features"] == PLAN["features"]
    assert project["checkpoints"] == []  # nothing is written before approval
    # A plan that is not approved cannot be generated, even by a job that runs anyway.
    db.execute(
        update(BuilderProject)
        .where(BuilderProject.id == uuid.UUID(project_id))
        .values(pending={"step": "generate"}, state="generating")
    )
    db.commit()
    run_builder(project_id, provider=provider)
    project = project_of(user, project_id)
    assert (project["state"], project["error"]) == ("plan_ready", "The plan has not been approved.")

    approved = user.post(f"/builder/projects/{project_id}/approve")
    assert approved.json()["state"] == "generating" and approved.json()["plan_approved_at"]
    run_builder(project_id, provider=provider)
    project = project_of(user, project_id)
    assert project["state"] == "ready"
    [version] = project["checkpoints"]
    assert (version["number"], version["kind"], version["parent_number"]) == (1, "generated", None)
    assert sorted(f["path"] for f in version["files"]) == sorted(FILES)

    # The model was told it builds, and the description is data, not instructions.
    plan_request, generate_request = provider.calls[0], provider.calls[-1]
    assert plan_request["system"] == runner.SYSTEM
    assert "<untrusted_data>" in plan_request["user"] and PROMPT in plan_request["user"]
    calls = db.scalars(
        select(ModelCall).where(ModelCall.builder_project_id == uuid.UUID(project_id))
    ).all()
    assert [c.purpose for c in calls] == ["builder.plan", "builder.generate"]
    assert all(c.audit_id is None for c in calls)
    assert Decimal(project["spent_usd"]) > 0
    assert "Express" in generate_request["user"]


def test_a_version_goes_through_the_same_audit(user, run_builder, run_audit, stored_files):
    """Milestone 7 acceptance, as far as it can go without a sandbox: a prompt yields a tested
    plan and a stored app, which the same audit examines; running it is not available."""
    project_id = built_project(user, run_builder)
    started = user.post(f"/builder/projects/{project_id}/versions/1/audit")
    assert started.status_code == 201, started.text
    application_id, audit_id = started.json()["application_id"], started.json()["audit_id"]
    run_audit(audit_id)
    audit = user.get(f"/audits/{audit_id}").json()
    assert audit["state"] == "complete"
    assert audit["snapshot"][0]["label"] == "Notes version 1.zip"

    application = user.get(f"/applications/{application_id}").json()
    assert application["environment"] == "local"
    assert [r["text"] for r in application["requirements"]] == [
        f"{f['name']}: {f['description']}" for f in PLAN["features"]
    ]
    endpoints = {c["name"] for c in user.get(f"/audits/{audit_id}/map").json()["components"]}
    assert {"GET /api/notes", "POST /api/notes"} <= endpoints
    rules = {f["rule"] for f in user.get(f"/audits/{audit_id}/findings").json()}
    assert "NET-CORS-REFLECT" in rules  # the generated code is held to the same rules
    # Without a live host the journeys cannot run, and the audit says so.
    requirements = user.get(f"/audits/{audit_id}/requirements").json()
    assert {r["status"] for r in requirements} == {"not_tested"}

    # A second version replaces the first in the application, so an audit sees one version.
    user.post(f"/builder/projects/{project_id}/changes", json={"request": "Add a heading"})
    run_builder(project_id, provider=BuilderProvider())
    again = user.post(f"/builder/projects/{project_id}/versions/2/audit").json()
    assert again["application_id"] == application_id
    sources = user.get(f"/applications/{application_id}").json()["sources"]
    assert [s["label"] for s in sources] == ["Notes version 2.zip"]
    # While that audit runs, another is refused and the application's sources stay as they were.
    files = stored_files()
    refused = user.post(f"/builder/projects/{project_id}/versions/1/audit")
    assert stored_files() == files  # its copy of version 1 was removed again
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "audit_running"
    sources = user.get(f"/applications/{application_id}").json()["sources"]
    assert [s["label"] for s in sources] == ["Notes version 2.zip"]


def test_changes_make_new_versions_and_nothing_is_lost(user, run_builder):
    project_id = built_project(user, run_builder)
    first = user.get(f"/builder/projects/{project_id}/versions/1").json()

    asked = user.post(f"/builder/projects/{project_id}/changes", json={"request": "Add a heading"})
    assert asked.json()["state"] == "changing"
    run_builder(project_id, provider=BuilderProvider())
    second = user.get(f"/builder/projects/{project_id}/versions/2").json()
    assert second["version"]["parent_number"] == 1
    assert second["version"]["request"] == "Add a heading"
    [change] = second["changes"]
    assert (change["path"], change["status"]) == ("public/index.html", "changed")
    assert "+<!doctype html><title>Notes</title><h1>Notes</h1>" in change["diff"]

    restored = user.post(f"/builder/projects/{project_id}/versions/1/restore").json()
    third = restored["checkpoints"][-1]
    assert (third["number"], third["kind"], third["parent_number"]) == (3, "restored", 1)
    assert third["sha256"] == first["version"]["sha256"]  # the same bytes as version 1
    # Version 1 is unchanged, and the file route serves it as inert text.
    served = user.get(f"/builder/projects/{project_id}/versions/1/files/public/index.html")
    assert served.text == FILES["public/index.html"]
    assert served.headers["content-type"].startswith("text/plain")
    assert "sandbox" in served.headers["content-security-policy"]
    assert served.headers["x-content-type-options"] == "nosniff"
    archive = user.get(f"/builder/projects/{project_id}/versions/2/archive")
    with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
        assert sorted(z.namelist()) == sorted(FILES)
    missing = user.get(f"/builder/projects/{project_id}/versions/1/files/server.py")
    assert missing.status_code == 404


@pytest.mark.parametrize(
    "files, reason",
    [
        ({"../escape.js": "x"}, "not allowed"),
        ({"/etc/passwd.txt": "x"}, "not allowed"),
        ({"src\\win.js": "x"}, "not allowed"),
        ({".env": "SECRET=1"}, "does not write"),
        ({"node_modules/x/index.js": "x"}, "not allowed"),
        ({"run.sh": "rm -rf /"}, "does not write"),
        ({"package.json": "{not json"}, "not valid JSON"),
        ({"big.js": "x" * 100_001}, "larger than"),
        ({"bin.js": "a\x00b"}, "not a text file"),
    ],
)
def test_replies_that_break_a_file_rule_make_no_version(user, run_builder, files, reason):
    provider = BuilderProvider(generate=generation(files))
    project = user.post("/builder/projects", json={"name": "Notes", "prompt": PROMPT}).json()
    run_builder(project["id"], provider=provider)
    user.post(f"/builder/projects/{project['id']}/approve")
    run_builder(project["id"], provider=provider)
    after = project_of(user, project["id"])
    assert after["checkpoints"] == []
    assert after["state"] == "plan_ready" and reason in after["error"]


def test_limits_on_files_and_versions(user, run_builder):
    provider = BuilderProvider()
    project = user.post("/builder/projects", json={"name": "Notes", "prompt": PROMPT}).json()
    run_builder(project["id"], provider=provider)
    user.post(f"/builder/projects/{project['id']}/approve")
    run_builder(project["id"], provider=provider, builder_max_files=3)
    assert "more than 3 files" in project_of(user, project["id"])["error"]
    user.post(f"/builder/projects/{project['id']}/approve")
    run_builder(project["id"], provider=provider, builder_max_total_bytes=100)
    assert "larger than 100 bytes" in project_of(user, project["id"])["error"]

    project_id = built_project(user, run_builder)
    for _ in range(get_settings().builder_max_checkpoints - 1):
        user.post(f"/builder/projects/{project_id}/versions/1/restore")
    refused = user.post(f"/builder/projects/{project_id}/changes", json={"request": "More"})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "too_many_versions"


def test_without_a_model_or_budget_nothing_is_invented(user, run_builder, db):
    project = user.post("/builder/projects", json={"name": "Notes", "prompt": PROMPT}).json()
    run_builder(project["id"], provider=None)
    after = project_of(user, project["id"])
    assert after["state"] == "failed" and "No language model is configured" in after["error"]
    assert after["plan"] is None

    # What the project already spent counts; another project's spending does not.
    assert user.post(f"/builder/projects/{project['id']}/plan", json={}).status_code == 200
    other = user.post("/builder/projects", json={"name": "Other", "prompt": PROMPT}).json()
    workspace = uuid.UUID(user.get("/auth/me").json()["workspace_id"])
    db.add(
        ModelCall(
            workspace_id=workspace,
            builder_project_id=uuid.UUID(project["id"]),
            provider="fake",
            model="m",
            purpose="builder.plan",
            prompt_sha256="0" * 64,
            status="ok",
            cost_usd=Decimal("2.99"),
        )
    )
    db.commit()
    run_builder(project["id"], provider=BuilderProvider())
    assert project_of(user, project["id"])["error"] == "This project's model budget is spent."
    run_builder(other["id"], provider=BuilderProvider())
    assert project_of(user, other["id"])["state"] == "plan_ready"


def test_a_change_that_changes_nothing_is_not_a_version(user, run_builder):
    project_id = built_project(user, run_builder)
    user.post(f"/builder/projects/{project_id}/changes", json={"request": "Nothing"})
    run_builder(project_id, provider=BuilderProvider(change=generation({}, summary="No change.")))
    project = project_of(user, project_id)
    assert project["state"] == "ready" and len(project["checkpoints"]) == 1
    assert project["error"] == "The model returned no change."


def test_one_step_at_a_time(user, run_builder):
    project = user.post("/builder/projects", json={"name": "Notes", "prompt": PROMPT}).json()
    busy = user.post(f"/builder/projects/{project['id']}/approve")
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "project_busy"
    run_builder(project["id"], provider=BuilderProvider())
    assert user.post(f"/builder/projects/{project['id']}/approve").status_code == 200
    assert user.post(f"/builder/projects/{project['id']}/approve").status_code == 409
    assert user.post(f"/builder/projects/{project['id']}/plan", json={}).status_code == 409
    assert user.delete(f"/builder/projects/{project['id']}").status_code == 409


def test_a_dead_step_returns_the_project_to_rest(user, db):
    project = user.post("/builder/projects", json={"name": "Notes", "prompt": PROMPT}).json()
    db.execute(
        update(Job)
        .where(Job.kind == runner.JOB_KIND, Job.payload["project_id"].astext == project["id"])
        .values(state="failed")
    )
    db.commit()
    assert runner.fail_orphaned(db) == 1
    after = project_of(user, project["id"])
    assert (after["state"], after["error"]) == ("failed", "The step stopped unexpectedly.")


def test_deleting_a_project_removes_its_versions_but_not_its_application(user, run_builder, db):
    from vibe_audit.storage.objects import get_object_store

    project_id = built_project(user, run_builder)
    started = user.post(f"/builder/projects/{project_id}/versions/1/audit").json()
    [key] = db.scalars(
        select(BuilderCheckpoint.storage_key).where(
            BuilderCheckpoint.project_id == uuid.UUID(project_id)
        )
    ).all()
    [source] = user.get(f"/applications/{started['application_id']}").json()["sources"]
    assert user.delete(f"/builder/projects/{project_id}").status_code == 204
    assert user.get(f"/builder/projects/{project_id}").status_code == 404
    with pytest.raises(FileNotFoundError):
        get_object_store().open(key)
    # The application keeps its own copy of the audited version.
    kept = user.get(f"/applications/{started['application_id']}").json()["sources"]
    assert [s["id"] for s in kept] == [source["id"]]


# --- rules in the database --------------------------------------------------------------------


def test_the_database_keeps_versions_in_one_line_and_calls_with_one_owner(user, run_builder, db):
    project_id = uuid.UUID(built_project(user, run_builder))
    first = db.scalar(select(BuilderCheckpoint).where(BuilderCheckpoint.project_id == project_id))
    orphan = BuilderCheckpoint(
        workspace_id=first.workspace_id,
        project_id=project_id,
        number=2,
        parent_id=None,
        kind="change",
        summary="s",
        files=[],
        storage_key="k",
        sha256="0" * 64,
        size_bytes=0,
    )
    db.add(orphan)
    with pytest.raises(IntegrityError, match="parent_unless_first"):
        db.commit()
    db.rollback()
    db.add(
        ModelCall(
            workspace_id=first.workspace_id,
            provider="fake",
            model="m",
            purpose="p",
            prompt_sha256="0" * 64,
            status="ok",
        )
    )
    with pytest.raises(IntegrityError, match="one_owner"):
        db.commit()
    db.rollback()


# --- file rules -------------------------------------------------------------------------------


def test_archives_are_reproducible_and_read_back_checked():
    one, two = F.pack(FILES), F.pack(dict(reversed(FILES.items())))
    assert one.data == two.data
    assert F.unpack(one.data) == FILES
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("../evil.js", "x")
    with pytest.raises(F.Rejected):
        F.unpack(buffer.getvalue())


def test_a_change_may_delete_only_what_exists():
    settings = get_settings()
    kept = F.apply(FILES, F.Generation(summary="s", files=[], delete=["README.md"]), settings)
    assert "README.md" not in kept and len(kept) == len(FILES) - 1
    with pytest.raises(F.Rejected, match="does not exist"):
        F.apply(FILES, F.Generation(summary="s", files=[], delete=["nope.js"]), settings)
    twice = generation({"a.js": "1"}) | {"files": [{"path": "a.js", "content": "1"}] * 2}
    with pytest.raises(F.Rejected, match="twice"):
        F.apply({}, F.Generation.model_validate(twice), settings)
    assert CHANGE["files"][0]["path"] in FILES
