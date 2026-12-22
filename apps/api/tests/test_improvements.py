"""Milestone 8: chosen findings, an approved fix, a re-audit, and an outcome for each finding."""

import json
import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from builder_fixtures import BuilderProvider, generation
from conftest import make_zip
from vibe_audit.applications.models import Source
from vibe_audit.audits.comparison import SOURCE_AGENTS
from vibe_audit.audits.models import AgentRun, Audit, EvidenceRecord, FindingEvidence, FindingRecord
from vibe_audit.core.settings import get_settings
from vibe_audit.improvements import outcomes
from vibe_audit.improvements.models import CycleFinding, ImprovementCycle

PACKAGE = json.dumps(
    {"name": "notes", "scripts": {"start": "node server.js"}, "dependencies": {"express": "4"}}
)
SERVER = """const express = require("express");
const cors = require("cors");
const store = require("./db");
const app = express();
app.use(cors({ origin: true, credentials: true }));
app.get("/api/calc", (req, res) => res.json(eval(req.query.expr)));
app.get("/api/notes/:id", async (req, res) => res.json(await store.note(req.params.id)));
app.listen(3000);
"""
QUERY = "  return db.query(`select * from notes where id = ${id}`);\n"
DB = "const db = require('./pool');\nexports.note = (id) => {\n" + QUERY + "};\n"
V1 = {"package.json": PACKAGE, "server.js": SERVER, "db.js": DB, "README.md": "# Notes\n"}

# The fix: CORS limited to one origin, no eval; the query moves to another file unchanged.
SERVER_FIXED = (
    SERVER.replace("origin: true", 'origin: "https://notes.example"')
    .replace("eval(req.query.expr)", "Number(req.query.expr)")
    .replace('require("./db")', 'require("./store")')
)
FIX = generation({"server.js": SERVER_FIXED, "store.js": DB}, "Fixed.", delete=["db.js"])
# The second fix parameterises the query, but brings the CORS problem back.
SAFE = (
    "const db = require('./pool');\nexports.note = (id) =>\n"
    "  db.query('select * from notes where id = $1', [id]);\n"
)
FIX_2 = generation(
    {
        "store.js": SAFE,
        "server.js": SERVER_FIXED.replace('origin: "https://notes.example"', "origin: true"),
    },
    "Fixed the query.",
)


def findings_of(user, audit_id):
    return {f["rule"]: f for f in user.get(f"/audits/{audit_id}/findings").json()}


def project_with(user, run_builder, files, change):
    provider = BuilderProvider(generate=generation(files), change=change)
    project = user.post("/builder/projects", json={"name": "Notes", "prompt": "A notes API"}).json()
    run_builder(project["id"], provider=provider)
    user.post(f"/builder/projects/{project['id']}/approve")
    run_builder(project["id"], provider=provider)
    return project["id"]


def cycle_of(user, cycle_id):
    return user.get(f"/cycles/{cycle_id}").json()


def by_rule(cycle):
    return {c["finding"]["rule"]: c for c in cycle["chosen"]}


# --- acceptance -------------------------------------------------------------------------------


def test_each_chosen_finding_ends_with_an_outcome_and_its_evidence(user, run_builder, run_audit):
    """Milestone 8 acceptance, on an app the builder made: the fix is a change the person
    approved, and the re-audit decides each finding from evidence."""
    project_id = project_with(user, run_builder, V1, FIX)
    started = user.post(f"/builder/projects/{project_id}/versions/1/audit").json()
    application_id, baseline = started["application_id"], started["audit_id"]
    run_audit(baseline)
    found = findings_of(user, baseline)
    rules = ["NET-CORS-REFLECT", "SEC-CODE-EVAL", "SEC-SQL-INJECTION"]
    assert set(rules) <= set(found), sorted(found)

    created = user.post(
        f"/applications/{application_id}/cycles",
        json={"audit_id": baseline, "finding_ids": [found[r]["id"] for r in rules]},
    )
    assert created.status_code == 201, created.text
    cycle = created.json()
    assert (cycle["number"], cycle["state"], cycle["builder_state"]) == (1, "open", "ready")
    # The suggested fix comes from the findings themselves, with their places.
    assert "eval" in cycle["suggested_fix"].lower() or "Code" in cycle["suggested_fix"]
    assert "db.js" in cycle["suggested_fix"]
    # Nothing changes until the person sends a fix request, and no re-audit before a fix exists.
    refused = user.post(f"/cycles/{cycle['id']}/reaudit")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "no_fix"

    provider = BuilderProvider(change=FIX)
    asked = user.post(f"/cycles/{cycle['id']}/fix", json={"request": cycle["suggested_fix"]})
    assert asked.status_code == 200, asked.text
    assert (asked.json()["fix_from_version"], asked.json()["builder_state"]) == (1, "changing")
    run_builder(project_id, provider=provider)
    # Sent to the model as data, exactly as the person approved it.
    assert json.dumps(cycle["suggested_fix"])[1:-1] in provider.calls[-1]["user"]
    assert cycle_of(user, cycle["id"])["fix_version"] == 2

    followup = user.post(f"/cycles/{cycle['id']}/reaudit").json()["followup_audit_id"]
    assert followup and followup != baseline
    run_audit(followup)

    done = cycle_of(user, cycle["id"])
    assert done["state"] == "complete" and done["completed_at"]
    outcome = by_rule(done)
    assert outcome["NET-CORS-REFLECT"]["outcome"] == "resolved"
    assert outcome["SEC-CODE-EVAL"]["outcome"] == "resolved"
    assert outcome["SEC-SQL-INJECTION"]["outcome"] == "not_resolved"
    assert "store.js" in outcome["SEC-SQL-INJECTION"]["note"]
    # Every outcome says what it rests on: the follow-up's findings and evidence, or the
    # follow-up agent run whose checks cover the baseline's.
    moved = outcome["SEC-SQL-INJECTION"]
    assert moved["followup_finding_ids"] and moved["evidence_ids"]
    evidence = {
        e["id"] for f in user.get(f"/audits/{followup}/findings").json() for e in f["evidence"]
    }
    assert set(moved["evidence_ids"]) <= evidence
    for rule in ("NET-CORS-REFLECT", "SEC-CODE-EVAL"):
        basis = outcome[rule]["basis"]
        assert basis["followup_run"] and basis["missing_checks"] == []
        assert basis["followup_sources"][0]["label"] == "Notes version 2.zip"
    assert done["outcomes"] == {"resolved": 2, "not_resolved": 1}

    # A second cycle fixes the query, but the fix brings the CORS problem back.
    second = user.post(
        f"/applications/{application_id}/cycles",
        json={"audit_id": followup, "finding_ids": [moved["followup_finding_ids"][0]]},
    ).json()
    user.post(f"/cycles/{second['id']}/fix", json={"request": "Parameterise the query."})
    run_builder(project_id, provider=BuilderProvider(change=FIX_2))
    third_audit = user.post(f"/cycles/{second['id']}/reaudit").json()["followup_audit_id"]
    run_audit(third_audit)
    after = cycle_of(user, second["id"])
    assert [c["outcome"] for c in after["chosen"]] == ["resolved"]
    assert [f["rule"] for f in after["changes"]["returned"]] == ["NET-CORS-REFLECT"]
    assert "NET-CORS-REFLECT" in {f["rule"] for f in after["changes"]["introduced"]}

    listed = user.get(f"/applications/{application_id}/cycles").json()
    assert [c["number"] for c in listed] == [2, 1]


def test_an_app_the_builder_did_not_make_is_fixed_by_its_owner(user, run_audit):
    app_id = user.create_app()["id"]
    assert user.upload(app_id, make_zip({k: v.encode() for k, v in V1.items()})).status_code == 201
    baseline = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(baseline)
    found = findings_of(user, baseline)
    cycle = user.post(
        f"/applications/{app_id}/cycles",
        json={"audit_id": baseline, "finding_ids": [found["SEC-CODE-EVAL"]["id"]]},
    ).json()
    assert cycle["builder_project_id"] is None and cycle["suggested_fix"] is None
    refused = user.post(f"/cycles/{cycle['id']}/fix", json={"request": "Fix it"})
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "no_builder"

    # The owner changes the code and replaces the source, then asks for the re-audit.
    [old] = user.get(f"/applications/{app_id}").json()["sources"]
    fixed = V1 | {"server.js": SERVER.replace("eval(req.query.expr)", "Number(req.query.expr)")}
    user.upload(app_id, make_zip({k: v.encode() for k, v in fixed.items()}))
    user.delete(f"/applications/{app_id}/sources/{old['id']}")
    followup = user.post(f"/cycles/{cycle['id']}/reaudit").json()["followup_audit_id"]
    again = user.post(f"/cycles/{cycle['id']}/reaudit")
    assert again.status_code == 409 and again.json()["error"]["code"] == "reaudit_started"
    run_audit(followup)
    [chosen] = cycle_of(user, cycle["id"])["chosen"]
    assert chosen["outcome"] == "resolved"


# --- outcome rules ----------------------------------------------------------------------------


@pytest.fixture
def settled(user, run_audit, db):
    """A completed cycle over two audits of the same code, every finding chosen."""
    app_id = user.create_app()["id"]
    user.upload(app_id, make_zip({k: v.encode() for k, v in V1.items()}))
    baseline = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(baseline)
    found = findings_of(user, baseline)
    cycle = user.post(
        f"/applications/{app_id}/cycles",
        json={"audit_id": baseline, "finding_ids": [f["id"] for f in found.values()]},
    ).json()
    followup = user.post(f"/cycles/{cycle['id']}/reaudit").json()["followup_audit_id"]
    run_audit(followup)
    return uuid.UUID(cycle["id"]), uuid.UUID(baseline), uuid.UUID(followup)


def decide_again(db, cycle_id):
    db.execute(
        update(CycleFinding)
        .where(CycleFinding.cycle_id == cycle_id)
        .values(outcome=None, note=None, decided_at=None, evidence_ids=[], basis=None)
    )
    cycle = db.get(ImprovementCycle, cycle_id)
    cycle.state, cycle.completed_at = "open", None
    db.flush()
    outcomes.decide(db, cycle)
    db.commit()


def test_unchanged_code_resolves_nothing(user, settled):
    cycle = cycle_of(user, settled[0])
    assert {c["outcome"] for c in cycle["chosen"]} == {"not_resolved"}
    assert all(c["evidence_ids"] for c in cycle["chosen"])
    assert cycle["changes"]["introduced"] == [] and cycle["changes"]["returned"] == []


def test_a_finding_found_again_and_worse_has_regressed(user, settled, db):
    cycle_id, baseline, _ = settled
    db.execute(
        update(FindingRecord)
        .where(FindingRecord.audit_id == baseline, FindingRecord.rule == "SEC-CODE-EVAL")
        .values(severity="low")
    )
    db.execute(
        update(FindingRecord)
        .where(FindingRecord.audit_id == baseline, FindingRecord.rule == "SEC-SQL-INJECTION")
        .values(verification="disputed")
    )
    decide_again(db, cycle_id)
    outcome = by_rule(cycle_of(user, cycle_id))
    assert outcome["SEC-CODE-EVAL"]["outcome"] == "regressed"
    assert "was low" in outcome["SEC-CODE-EVAL"]["note"]
    assert outcome["SEC-SQL-INJECTION"]["outcome"] == "regressed"
    assert cycle_of(user, cycle_id)["chosen"][0]["outcome"] == "regressed"  # listed first


def test_absence_proves_nothing_when_the_checks_did_not_run_again(user, settled, db):
    cycle_id, _, followup = settled
    # The follow-up "lost" the findings, but its Security agent skipped a check it ran before.
    for f in db.scalars(
        select(FindingRecord).where(
            FindingRecord.audit_id == followup, FindingRecord.agent == "security"
        )
    ):
        db.delete(f)
    run = db.scalar(
        select(AgentRun).where(AgentRun.audit_id == followup, AgentRun.agent == "security")
    )
    run.coverage = [c for c in run.coverage if not c["check"].startswith("Code patterns")]
    db.flush()
    decide_again(db, cycle_id)
    outcome = by_rule(cycle_of(user, cycle_id))
    assert outcome["SEC-CODE-EVAL"]["outcome"] == "not_checked"
    assert "did not repeat" in outcome["SEC-CODE-EVAL"]["note"]
    assert outcome["SEC-CODE-EVAL"]["basis"]["missing_checks"]

    # The same with the whole agent gone.
    db.delete(run)
    db.flush()
    decide_again(db, cycle_id)
    outcome = by_rule(cycle_of(user, cycle_id))
    assert "did not complete" in outcome["SEC-CODE-EVAL"]["note"]
    # With the checks intact, a finding that is really gone is resolved.
    assert outcome["NET-CORS-REFLECT"]["outcome"] == "not_resolved"


def test_a_finding_is_new_only_if_the_baseline_would_have_found_it(user, settled, db):
    cycle_id, baseline, _ = settled
    run = db.scalar(
        select(AgentRun).where(AgentRun.audit_id == baseline, AgentRun.agent == "security")
    )
    run.coverage = [c for c in run.coverage if not c["check"].startswith("Code patterns")]
    # Found by the check that only the follow-up made.
    db.execute(
        update(FindingRecord)
        .where(FindingRecord.audit_id == baseline, FindingRecord.rule == "SEC-CODE-EVAL")
        .values(fingerprint="0" * 64)
    )
    db.flush()
    decide_again(db, cycle_id)
    changes = cycle_of(user, cycle_id)["changes"]
    assert "security" not in changes["compared_agents"] and "network" in changes["compared_agents"]
    assert changes["introduced"] == []


@pytest.mark.parametrize(
    ("server", "reason"),
    [
        (SERVER.encode("utf-16"), "server.js (not plain text)"),
        (SERVER.encode() + b"//" + b"x" * 1024 * 1024, "server.js (too large)"),
        (None, "reading stopped at the size limit"),
    ],
)
def test_a_file_that_could_not_be_read_resolves_nothing(user, run_audit, server, reason):
    """The problem is still in the file, but the follow-up cannot see it."""
    app_id = user.create_app()["id"]
    source = user.upload(app_id, make_zip({k: v.encode() for k, v in V1.items()})).json()
    baseline = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(baseline)
    found = findings_of(user, baseline)
    cycle = user.post(
        f"/applications/{app_id}/cycles",
        json={"audit_id": baseline, "finding_ids": [f["id"] for f in found.values()]},
    ).json()
    user.delete(f"/applications/{app_id}/sources/{source['id']}")
    fixed = {k: v.encode() for k, v in V1.items()}
    if server is not None:
        fixed["server.js"] = server
    user.upload(app_id, make_zip(fixed))
    followup = user.post(f"/cycles/{cycle['id']}/reaudit").json()["followup_audit_id"]
    # Without a changed file, a lower limit stops reading after package.json.
    run_audit(followup, **({} if server else {"analysis_max_total_bytes": len(PACKAGE)}))

    after = by_rule(cycle_of(user, cycle["id"]))
    assert after["NET-CORS-REFLECT"]["outcome"] == "not_checked"
    assert reason in after["NET-CORS-REFLECT"]["note"]
    assert any(reason in u for u in after["NET-CORS-REFLECT"]["basis"]["unread_source"])

    # The plain comparison claims nothing either: not that it was fixed, nor, once the file can be
    # read again, that it is new.
    def network_change(newer, older, side):
        diff = user.get(f"/audits/{newer}/compare/{older}").json()
        assert not [f for f in diff["resolved"] + diff["new"] if f["agent"] in SOURCE_AGENTS]
        change = next(c for c in diff["coverage_changes"] if c["agent"] == "network")
        assert any(reason in u for u in change[side])

    network_change(followup, baseline, "unread_after")
    [source] = user.get(f"/applications/{app_id}").json()["sources"]
    user.delete(f"/applications/{app_id}/sources/{source['id']}")
    user.upload(app_id, make_zip({k: v.encode() for k, v in V1.items()}))
    third = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(third)
    network_change(third, followup, "unread_before")


def test_check_names_are_compared_without_their_counts():
    assert outcomes.kind("Test code (3 files)") == outcomes.kind("Test code (12 files)")
    assert outcomes.kind("Test code (3 files)") != outcomes.kind("Static security rules")


# --- choosing findings ------------------------------------------------------------------------


def test_what_can_be_chosen(user, run_audit, db, client):
    app_id = user.create_app()["id"]
    user.upload(app_id, make_zip({k: v.encode() for k, v in V1.items()}))
    first = user.post(f"/applications/{app_id}/audits").json()["id"]
    unfinished = user.post(
        f"/applications/{app_id}/cycles",
        json={"audit_id": first, "finding_ids": [str(uuid.uuid4())]},
    )
    assert (
        unfinished.status_code == 409 and unfinished.json()["error"]["code"] == "audit_not_complete"
    )
    run_audit(first)
    found = findings_of(user, first)

    def choose(*ids, audit=first):
        return user.post(
            f"/applications/{app_id}/cycles", json={"audit_id": audit, "finding_ids": list(ids)}
        )

    assert choose(str(uuid.uuid4())).json()["error"]["code"] == "unknown_finding"
    second = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(second)
    elsewhere = choose(findings_of(user, second)["SEC-CODE-EVAL"]["id"])
    assert elsewhere.status_code == 422 and elsewhere.json()["error"]["code"] == "unknown_finding"
    eval_id = uuid.UUID(found["SEC-CODE-EVAL"]["id"])
    db.execute(
        update(FindingRecord).where(FindingRecord.id == eval_id).values(verification="refuted")
    )
    db.commit()
    assert choose(str(eval_id)).json()["error"]["code"] == "finding_refuted"
    sql_id = uuid.UUID(found["SEC-SQL-INJECTION"]["id"])
    evidence = db.scalars(
        select(FindingEvidence.evidence_id).where(FindingEvidence.finding_id == sql_id)
    ).all()
    db.execute(
        update(EvidenceRecord)
        .where(EvidenceRecord.id.in_(evidence))
        .values(method="model_inference")
    )
    db.commit()
    opinion = choose(str(sql_id))
    assert opinion.status_code == 422 and opinion.json()["error"]["code"] == "finding_is_opinion"

    cors = found["NET-CORS-REFLECT"]["id"]
    one = choose(cors)
    assert one.status_code == 201
    busy = choose(cors)
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "cycle_open"
    assert user.post(f"/cycles/{one.json()['id']}/cancel").json()["state"] == "cancelled"
    assert user.post(f"/cycles/{one.json()['id']}/reaudit").status_code == 409
    assert choose(cors).status_code == 201

    # A finding from another application's audit is unknown here.
    other = client().register()
    assert other.get(f"/cycles/{one.json()['id']}").status_code == 404


def test_limits(user, run_audit, app):
    app_id = user.create_app()["id"]
    user.upload(app_id, make_zip({k: v.encode() for k, v in V1.items()}))
    audit = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(audit)
    ids = [f["id"] for f in findings_of(user, audit).values()]
    limited = get_settings().model_copy(
        update={"improvement_max_findings": 1, "improvement_max_cycles": 1}
    )
    app.dependency_overrides[get_settings] = lambda: limited
    try:
        many = user.post(
            f"/applications/{app_id}/cycles", json={"audit_id": audit, "finding_ids": ids[:2]}
        )
        assert many.json()["error"]["code"] == "too_many_findings"
        first = user.post(
            f"/applications/{app_id}/cycles", json={"audit_id": audit, "finding_ids": ids[:1]}
        )
        user.post(f"/cycles/{first.json()['id']}/cancel")
        again = user.post(
            f"/applications/{app_id}/cycles", json={"audit_id": audit, "finding_ids": ids[:1]}
        )
        assert again.status_code == 409 and again.json()["error"]["code"] == "too_many_cycles"
    finally:
        del app.dependency_overrides[get_settings]


def test_the_database_keeps_chosen_findings_in_the_baseline(user, settled, db):
    cycle_id, _, followup = settled
    cycle = db.get(ImprovementCycle, cycle_id)
    stranger = db.scalars(
        select(FindingRecord.id).where(FindingRecord.audit_id == followup)
    ).first()
    db.add(
        CycleFinding(
            cycle_id=cycle_id,
            finding_id=stranger,
            workspace_id=cycle.workspace_id,
            baseline_audit_id=followup,
        )
    )
    with pytest.raises(IntegrityError, match="fk_improvement_findings_baseline"):
        db.commit()
    db.rollback()
    row = db.scalars(select(CycleFinding).where(CycleFinding.cycle_id == cycle_id)).first()
    row.note = None
    with pytest.raises(IntegrityError, match="outcome_explained"):
        db.commit()
    db.rollback()


def test_a_cancelled_cycle_gets_no_outcomes(user, run_audit):
    app_id = user.create_app()["id"]
    user.upload(app_id, make_zip({k: v.encode() for k, v in V1.items()}))
    baseline = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(baseline)
    finding = findings_of(user, baseline)["SEC-CODE-EVAL"]["id"]
    cycle = user.post(
        f"/applications/{app_id}/cycles", json={"audit_id": baseline, "finding_ids": [finding]}
    ).json()
    followup = user.post(f"/cycles/{cycle['id']}/reaudit").json()["followup_audit_id"]
    assert user.post(f"/cycles/{cycle['id']}/cancel").status_code == 200
    run_audit(followup)
    after = cycle_of(user, cycle["id"])
    assert after["state"] == "cancelled" and after["chosen"][0]["outcome"] is None


def cycle_with(user, run_audit, before, after, *rules):
    """Audit `before`, choose the findings of these rules, replace the source, audit `after`."""
    app_id = user.create_app()["id"]
    source = user.upload(app_id, make_zip(before)).json()
    baseline = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(baseline)
    found = findings_of(user, baseline)
    cycle = user.post(
        f"/applications/{app_id}/cycles",
        json={"audit_id": baseline, "finding_ids": [found[r]["id"] for r in rules]},
    ).json()
    user.delete(f"/applications/{app_id}/sources/{source['id']}")
    user.upload(app_id, make_zip(after))
    return cycle["id"], user.post(f"/cycles/{cycle['id']}/reaudit").json()["followup_audit_id"]


def test_a_file_neither_audit_could_read_does_not_block_an_outcome(user, run_audit):
    before = {k: v.encode() for k, v in V1.items()}
    fixed = before | {"server.js": SERVER_FIXED.encode()}
    data = b"\x00\x01" * 100
    cycle_id, followup = cycle_with(
        user, run_audit, before | {"data.js": data}, fixed | {"data.js": data}, "SEC-CODE-EVAL"
    )
    run_audit(followup)
    [chosen] = cycle_of(user, cycle_id)["chosen"]
    assert chosen["outcome"] == "resolved" and chosen["basis"]["unread_source"] == []

    # A file only the baseline could not read: what is in it now may have been there before.
    hidden = before | {"extra.js": "eval(process.argv[2]);\n".encode("utf-16")}
    shown = fixed | {"extra.js": b"eval(process.argv[2]);\n"}
    cycle_id, followup = cycle_with(user, run_audit, hidden, shown, "NET-CORS-REFLECT")
    run_audit(followup)
    changes = cycle_of(user, cycle_id)["changes"]
    assert changes["introduced"] == [] and "security" not in changes["compared_agents"]


def test_a_source_that_could_not_be_opened_resolves_nothing(user, run_audit, db):
    before = {k: v.encode() for k, v in V1.items()}
    cycle_id, followup = cycle_with(user, run_audit, before, before, "SEC-CODE-EVAL")
    # The vulnerable source's file is gone; a second, readable one keeps every check running.
    audit = db.get(Audit, uuid.UUID(followup))
    [entry] = audit.snapshot
    gone = entry | {"label": "gone.zip", "storage_key": entry["storage_key"][:-4] + "none"}
    user.upload(user.create_app()["id"], make_zip({"package.json": PACKAGE.encode()}))
    other = db.scalars(select(Source).order_by(Source.created_at.desc())).first()
    readable = entry | {
        "label": "readable.zip",
        "storage_key": other.storage_key,
        "sha256": other.sha256,
    }
    audit.snapshot = [gone, readable]
    db.commit()
    run_audit(followup)
    [chosen] = cycle_of(user, cycle_id)["chosen"]
    assert chosen["outcome"] == "not_checked"
    assert "gone.zip (could not be opened)" in chosen["note"]
