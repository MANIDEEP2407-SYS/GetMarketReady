"""The Product agent: measured page problems, a model's heuristic opinions, and feature value."""

import dataclasses
import json
import uuid

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from conftest import FakeProvider, real_browser
from product_fixtures import product_site
from security_fixtures import live_app, loopback_settings, probers_for
from vibe_audit.activity.models import AuditEvent
from vibe_audit.analysis.browser import StepBlocked
from vibe_audit.analysis.measure import measure
from vibe_audit.audits.models import AgentRun, Audit, FeatureAssessmentRecord

FEATURES = ["Search the deals", "Daily newsletter", "Gift wrapping"]
HELP = 'go to /help\nexpect text "Answers"'
MISSING = "go to /gone"


class ProductProvider(FakeProvider):
    """Answers the heuristic review and the feature analysis; anything else gets default text."""

    def __init__(self, issues, assessments):
        super().__init__(json.dumps({"summary": "A deals site.", "components": []}))
        self.issues = json.dumps({"issues": issues})
        self.assessments = json.dumps({"assessments": assessments})

    def send(self, **request):
        reply = super().send(**request)
        if "Nielsen" in request["system"] + request["user"]:
            return dataclasses.replace(reply, text=self.issues)
        if "value of each feature" in request["system"] + request["user"]:
            return dataclasses.replace(reply, text=self.assessments)
        return reply


def site_app(user, db, url, *, authorize=True):
    app_id = live_app(user, db, url, authorize=authorize)
    body = {
        "name": "Deals",
        "description": "Daily deals",
        "main_purpose": "Help shoppers find today's discounts",
        "target_audience": "Bargain hunters",
        "expected_features": FEATURES,
    }
    response = user.put(f"/applications/{app_id}", json=body)
    assert response.status_code == 200, response.text
    for name, script in (("Help", HELP), ("Gone", MISSING)):
        journey = {"name": name, "script": script, "requirement_id": None}
        assert user.post(f"/applications/{app_id}/journeys", json=journey).status_code == 201
    return app_id, {r["text"]: r["id"] for r in response.json()["requirements"]}


def audit_of(user, db, run_audit, app_id, provider=None, browsers=None, **overrides):
    audit_id = user.post(f"/applications/{app_id}/audits").json()["id"]
    db.execute(update(Audit).where(Audit.id == uuid.UUID(audit_id)).values(budget={"model_usd": 1}))
    db.commit()
    run_audit(
        audit_id,
        provider=provider,
        probers=probers_for(loopback_settings()),
        browsers=browsers or real_browser(),
        probe_allow_loopback=True,
        probe_min_interval_seconds=0,
        **overrides,
    )
    audit = user.get(f"/audits/{audit_id}").json()
    assert audit["state"] == "complete", audit
    return audit_id, audit


def product(audit):
    return next(r for r in audit["runs"] if r["agent"] == "product")


def test_measurements_and_opinions_are_kept_apart(user, db, run_audit):
    """Milestone 5 acceptance: measured results and heuristics are visibly distinct, and
    low-certainty removals ask the user."""
    provider = ProductProvider(
        issues=[
            {
                "page": "p1",
                "heuristic": "Help and documentation",
                "problem": "The search box has no hint about what can be searched.",
                "recommendation": "Add a short hint next to the search box.",
                "severity": "medium",
                "confidence": 0.95,
            },
            {
                "page": "p9",
                "heuristic": "Error prevention",
                "problem": "A page that was never measured.",
                "recommendation": "None.",
                "severity": "low",
                "confidence": 0.5,
            },
        ],
        assessments=[
            {
                "feature": "f1",
                "classification": "essential",
                "purpose_understood": True,
                "rationale": "Shoppers come to find deals.",
                "certainty": 0.9,
            },
            {
                "feature": "f2",
                "classification": "unnecessary",
                "purpose_understood": True,
                "rationale": "Shoppers can visit the site instead.",
                "certainty": 0.95,
            },
            {
                "feature": "f3",
                "classification": "harmful",
                "purpose_understood": False,
                "rationale": "Unclear what wrapping means for a deals site.",
                "certainty": 0.9,
            },
            {
                "feature": "f9",
                "classification": "redundant",
                "purpose_understood": True,
                "rationale": "Not a stated feature.",
                "certainty": 0.5,
            },
        ],
    )
    with product_site() as (server, url):
        app_id, requirements = site_app(user, db, url)
        audit_id, audit = audit_of(user, db, run_audit, app_id, provider, product_lcp_poor_ms=1)
        requests = list(server.requests)

    assert not [r for r in requests if r[0] == "POST"]  # measuring only loads pages

    # Measurements: both pages, with the numbers the browser observed.
    pages = {p["url"].removeprefix(url): p for p in user.get(f"/audits/{audit_id}/pages").json()}
    assert set(pages) == {"/", "/help", "/gone"}
    poor, clean, gone = pages["/"], pages["/help"], pages["/gone"]
    # An error page is reported but not measured: its defaults are not the product's problems.
    assert (gone["status"], gone["http_status"], gone["violations"]) == ("blocked", 404, [])
    assert "HTTP 404" in gone["reason"]
    assert poor["status"] == clean["status"] == "measured"
    assert {v["id"] for v in poor["violations"]} == {"image-alt", "label"}
    assert clean["violations"] == []
    assert poor["mobile"]["overflow_px"] > 100 and not poor["mobile"]["viewport_meta"]
    assert clean["mobile"]["overflow_px"] == 0 and clean["mobile"]["viewport_meta"]
    assert poor["desktop"]["lcp_ms"] > 0 and poor["files"] == ["mobile", "screenshot"]
    shot = user.get(f"/audits/{audit_id}/evidence/{poor['evidence_id']}/files/mobile")
    assert shot.status_code == 200 and shot.content.startswith(b"\x89PNG")

    # Findings: measured ones are verified; the model's opinion is a labelled hypothesis.
    findings = user.get(f"/audits/{audit_id}/findings").json()
    mine = [f for f in findings if f["agent"] == "product"]
    by_rule = {}
    for f in mine:
        by_rule.setdefault(f["rule"], []).append(f)
    a11y = {f["subject"].split(" ")[0]: f for f in by_rule["PROD-A11Y"]}
    assert set(a11y) == {"image-alt", "label"}
    assert a11y["image-alt"]["severity"] == "high"  # axe impact 'critical'
    for f in by_rule["PROD-A11Y"] + by_rule["PROD-MOBILE-OVERFLOW"] + by_rule["PROD-NO-VIEWPORT"]:
        assert (f["verification"], f["basis"]) == ("verified", "measured")
    assert [f["subject"] for f in by_rule["PROD-MOBILE-OVERFLOW"]] == [poor["final_url"]]
    assert by_rule["PROD-NO-VIEWPORT"][0]["subject"] == poor["final_url"]
    assert len(by_rule["PROD-SLOW-LCP"]) == 2  # the threshold was lowered for this test
    [heuristic] = by_rule["PROD-HEURISTIC"]  # the issue on an unknown page was dropped
    assert heuristic["verification"] == "hypothesis" and heuristic["basis"] == "model_opinion"
    assert heuristic["confidence"] == 0.6  # 0.95 was asked for; opinions are capped
    assert heuristic["severity"] == "medium"
    assert {e["method"] for e in heuristic["evidence"]} == {
        "runtime_observation",
        "model_inference",
    }
    order = [f["verification"] for f in findings]
    assert order == sorted(order, key=lambda v: v != "verified")  # opinions never outrank

    sent = next(c for c in provider.calls if "Nielsen" in c["system"] + c["user"])
    assert "<untrusted_data>" in sent["user"] and "Deals" in sent["user"]
    assert url not in sent["user"]  # pages are named p1, p2 and by path, not by address

    # Feature value: capped certainty; every negative and every unclear purpose asks the user.
    features = {f["feature"]: f for f in user.get(f"/audits/{audit_id}/features").json()}
    assert set(features) == set(FEATURES)
    essential, newsletter, wrapping = (features[name] for name in FEATURES)
    assert (essential["classification"], essential["needs_user_confirmation"]) == (
        "essential",
        False,
    )
    assert newsletter["classification"] == "unnecessary" and newsletter["certainty"] == 0.6
    assert newsletter["needs_user_confirmation"] and "Should it stay" in newsletter["question"]
    assert wrapping["classification"] == "optional"  # never 'harmful' when not understood
    assert wrapping["question"] == "What is this feature for, and who uses it?"
    assert "could not tell" in wrapping["rationale"]
    assert all(f["basis"] == "model_opinion" for f in features.values())
    assert newsletter["requirement_id"] == requirements["Daily newsletter"]
    sent = next(c for c in provider.calls if "value of each feature" in c["system"] + c["user"])
    assert requirements["Daily newsletter"] not in sent["user"]  # aliases, not ids

    # The decision is recorded and logged; nothing in the application changes.
    path = f"/audits/{audit_id}/features/{newsletter['id']}/decision"
    assert user.post(path, json={"decision": "delete it"}).status_code == 422
    decided = user.post(path, json={"decision": "keep"}).json()
    assert decided["decision"] == "keep" and decided["decided_at"]
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "feature.decided"))

    coverage = {c["check"]: c for c in product(audit)["coverage"]}
    assert not coverage["Keyboard and screen reader use"]["performed"]
    assert not coverage["Performance for real users (field data)"]["performed"]
    assert any(c.startswith("Automated accessibility rules") for c in coverage)


def test_without_a_model_only_measurements_are_reported(user, db, run_audit):
    with product_site() as (server, url):
        app_id, _ = site_app(user, db, url)
        audit_id, audit = audit_of(user, db, run_audit, app_id)
        assert server.requests

    rules = {f["rule"] for f in user.get(f"/audits/{audit_id}/findings").json()}
    assert "PROD-A11Y" in rules and "PROD-HEURISTIC" not in rules
    assert user.get(f"/audits/{audit_id}/features").json() == []
    skipped = {c["check"]: c["reason"] for c in product(audit)["coverage"] if not c["performed"]}
    reason = "No language model is configured."
    assert skipped["Heuristic review of the measured pages (a language model's opinion)"] == reason
    assert skipped["Feature Value Analysis (a language model's judgement; you decide)"] == reason


def test_no_page_is_measured_without_consent(user, db, run_audit):
    opened = []

    def browsers(base):
        # Record rather than raise: the agent reports a browser that fails to start as a
        # coverage gap, which would hide the attempt.
        opened.append(base)
        raise RuntimeError("no browser in this test")

    with product_site() as (server, url):
        app_id, _ = site_app(user, db, url, authorize=False)
        audit_id, audit = audit_of(user, db, run_audit, app_id, browsers=browsers)
        requests = [r for r in server.requests if r[1] != "/.well-known/vibe-audit.txt"]

    assert requests == [] and opened == []
    assert user.get(f"/audits/{audit_id}/pages").json() == []
    skipped = [c for c in product(audit)["coverage"] if not c["performed"]]
    assert any(c["check"] == "Page measurements of 127.0.0.1" for c in skipped)


def test_measuring_refuses_other_hosts():
    class Runner:
        host = "127.0.0.1"

    with pytest.raises(StepBlocked, match="not on the tested host"):
        measure(Runner(), "http://example.com/")


def test_the_database_refuses_an_uncertain_removal_that_does_not_ask(user, db, run_audit):
    with product_site() as (_server, url):
        app_id, _ = site_app(user, db, url)
        audit_id, _ = audit_of(user, db, run_audit, app_id)
    page = user.get(f"/audits/{audit_id}/pages").json()[0]
    audit = db.get(Audit, uuid.UUID(audit_id))
    run_id = db.scalar(
        select(AgentRun.id).where(AgentRun.audit_id == audit.id, AgentRun.agent == "product")
    )
    db.add(
        FeatureAssessmentRecord(
            workspace_id=audit.workspace_id,
            audit_id=audit.id,
            agent_run_id=run_id,
            feature="Gift wrapping",
            classification="unnecessary",
            rationale="r",
            certainty=0.6,
            needs_user_confirmation=False,
            evidence_id=uuid.UUID(page["evidence_id"]),
        )
    )
    with pytest.raises(IntegrityError, match="uncertain_negative_asks"):
        db.commit()
    db.rollback()
