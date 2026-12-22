"""The Chief agent: reconciliation, scoring, the report and version comparison."""

import dataclasses
import http.server
import json
import threading
import uuid
from contextlib import contextmanager

import pytest
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from conftest import FakeProvider, real_browser
from security_fixtures import (
    CLEAN,
    VULNERABLE,
    app_zip,
    live_app,
    loopback_settings,
    probers_for,
    site,
)
from shop import shop_zip
from vibe_audit.audits import report, scoring
from vibe_audit.audits.models import AgentRun, Audit, FindingReconciliation, FindingRecord
from vibe_audit.contracts import (
    AgentId,
    ChiefResult,
    Deduction,
    DimensionScore,
    Readiness,
    Reconciliation,
    SummaryClaim,
)

TOKEN = "t0ken"


class SummaryProvider(FakeProvider):
    """Answers the report summary request; anything else gets the default text."""

    def __init__(self, claims):
        super().__init__(json.dumps({"summary": "A shop.", "components": []}))
        self.claims = json.dumps({"claims": claims})

    def send(self, **request):
        reply = super().send(**request)
        if "summary at the top of an audit report" in request["system"] + request["user"]:
            return dataclasses.replace(reply, text=self.claims)
        return reply


def audit_live(user, db, run_audit, url, *, files=None, provider=None, browsers=None):
    app_id = live_app(user, db, url, token=TOKEN)
    assert user.upload(app_id, files or shop_zip()).status_code == 201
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
    )
    audit = user.get(f"/audits/{audit_id}").json()
    assert audit["state"] == "complete", audit
    return app_id, audit_id, audit


def by_rule(user, audit_id):
    out = {}
    for f in user.get(f"/audits/{audit_id}/findings").json():
        out.setdefault(f["rule"], []).append(f)
    return out


# --- acceptance ---------------------------------------------------------------------------------


def test_a_contradiction_is_followed_up_then_shown_as_disputed(user, db, run_audit):
    """Milestone 6 acceptance: the source says CORS accepts any origin with credentials, the
    live site does not. One targeted follow-up runs; the finding stays visible as disputed and
    stops counting against the score. Every report claim resolves to evidence."""
    provider = SummaryProvider(
        [
            {"text": "CORS in the source may let other sites act for users.", "findings": ["F1"]},
            {"text": "A claim about a finding that does not exist.", "findings": ["F99"]},
            {"text": "A claim that cites nothing.", "findings": []},
        ]
    )
    with site("secure", token=TOKEN) as (server, url):
        _, audit_id, audit = audit_live(user, db, run_audit, url, provider=provider)
        requests = list(server.requests)

    [cors] = by_rule(user, audit_id)["NET-CORS-REFLECT"]
    assert cors["verification"] == "disputed"
    r = cors["reconciliation"]
    assert (r["relation"], r["previous"]) == ("contradicts", "verified")
    assert "did not observe" in r["note"] and "Check it before acting" in r["note"]
    # The follow-up asked the site for CORS on the home page and on endpoints from the map.
    followed = [path for method, path in requests if method == "GET" and path.startswith("/api")]
    assert followed, requests

    document = user.get(f"/audits/{audit_id}/report").json()
    assert report.check(document) == []
    finding = next(f for f in document["findings"] if f["id"] == cors["id"])
    assert finding["reconciliation"]["evidence_ids"]
    follow_up = document["evidence"][finding["reconciliation"]["evidence_ids"][0]]
    assert follow_up["tool"] == "vibe-audit/chief" and follow_up["method"] == "runtime_observation"
    assert follow_up["summary"].startswith("CORS follow-up")
    network = next(d for d in document["dimensions"] if d["dimension"] == "network")
    assert cors["id"] not in [d["finding_id"] for d in network.get("deductions", [])]

    # Only the sentence that cites a real finding survives, and it points at the top finding.
    [claim] = document["summary"]
    assert claim["finding_ids"] == [document["findings"][0]["id"]]
    chief = next(run for run in audit["runs"] if run["agent"] == "chief")
    assert any(
        c["check"].startswith("Follow-up: CORS") and c["performed"] for c in chief["coverage"]
    )


def test_agreement_corroborates_and_a_security_high_caps_readiness(user, db, run_audit):
    with site("insecure", token=TOKEN) as (_server, url):
        _, audit_id, audit = audit_live(user, db, run_audit, url)

    rules = by_rule(user, audit_id)
    [cors] = rules["NET-CORS-REFLECT"]
    [live] = rules["SEC-RT-CORS-REFLECT"]
    assert cors["verification"] == "verified"
    assert cors["reconciliation"]["relation"] == "corroborates"
    assert cors["reconciliation"]["related_finding_id"] == live["id"]

    readiness = audit["scores"]["readiness"]
    assert readiness["value"] <= scoring.SECURITY_HIGH_CAP
    assert any("high security" in c for c in readiness["caps"])
    assert audit["scores"]["rules_version"] == scoring.RULES_VERSION
    document = user.get(f"/audits/{audit_id}/report").json()
    assert report.check(document) == []
    # Confirmed findings come first, and the summary is absent without a model, not invented.
    verified = [f["verification"] == "verified" for f in document["findings"]]
    assert verified == sorted(verified, reverse=True)
    assert document["summary"] == []


@contextmanager
def flaky_site():
    """The first page load by a browser fails with 500; every other request succeeds."""
    state = {"failed": False}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/.well-known/vibe-audit.txt":
                body, status = f"vibe-audit-verification={TOKEN}\n".encode(), 200
            elif self.path == "/" and "Chrome" in self.headers.get("User-Agent", ""):
                status = 500 if not state["failed"] else 200
                state["failed"] = True
                body = b"<!doctype html><html lang='en'><title>Shop</title><h1>Shop</h1></html>"
            else:
                body, status = b"<!doctype html><html lang='en'><title>Shop</title></html>", 200
            self.send_response(status)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def test_a_page_that_loads_later_is_disputed_not_dropped(user, db, run_audit):
    with flaky_site() as url:
        _, audit_id, _ = audit_live(user, db, run_audit, url, files=app_zip(CLEAN))
    [page] = by_rule(user, audit_id)["FUNC-PAGE-UNAVAILABLE"]
    assert page["verification"] == "disputed"  # still listed, no longer counted
    assert "intermittent" in page["reconciliation"]["note"]


# --- scoring rules ------------------------------------------------------------------------------


def scored(agent, rule, severity, verification="verified", confidence=0.9):
    return scoring.Scored(uuid.uuid4(), agent, rule, severity, verification, confidence)


def run(performed=5, skipped=0, state="complete"):
    items = [{"check": f"c{i}", "performed": True} for i in range(performed)]
    items += [{"check": f"s{i}", "performed": False, "reason": "r"} for i in range(skipped)]
    return {"state": state, "coverage": items}


def test_repeats_count_less_and_hypotheses_count_nothing():
    findings = [
        scored("security", "SEC-SQL", "high"),
        scored("security", "SEC-SQL", "high"),
        scored("security", "SEC-SQL", "high"),
        scored("security", "SEC-EVAL", "high", "hypothesis", 0.5),
        scored("security", "SEC-RT", "medium", "disputed"),
    ]
    score = scoring.dimension(AgentId.SECURITY, run(), findings)
    assert [d.points for d in score.deductions] == [20, 10, 5]
    assert score.value == 65


def test_each_failed_journey_costs_its_share_of_the_journeys_that_ran():
    one = scored("functional", "FUNC-JOURNEY-FAILED", "medium", confidence=0.95)
    assert scoring.dimension(AgentId.FUNCTIONAL, run(), [one], journeys_run=4).value == 75
    both = [one, scored("functional", "FUNC-JOURNEY-FAILED", "medium", confidence=0.95)]
    every = scoring.dimension(AgentId.FUNCTIONAL, run(), both, journeys_run=2)
    assert every.value == 0
    assert [d.reason for d in every.deductions] == ["failed journey, one of 2 that ran"] * 2


def test_low_coverage_or_a_failed_agent_has_no_score():
    thin = scoring.dimension(AgentId.NETWORK, run(performed=1, skipped=4), [])
    assert thin.value is None and "20%" in thin.withheld_reason
    failed = scoring.dimension(AgentId.PRODUCT, run(state="failed"), [])
    assert failed.value is None and "failed" in failed.withheld_reason
    missing = scoring.dimension(AgentId.FUNCTIONAL, None, [])
    assert missing.value is None and "did not run" in missing.withheld_reason


def test_gates_stop_good_scores_hiding_serious_problems():
    critical = scored("network", "NET-X", "critical")
    scores = [
        scoring.dimension(a, run(), [critical] if a == AgentId.NETWORK else [])
        for a in scoring.WEIGHTS
    ]
    assert [s.value for s in scores if s.dimension != AgentId.NETWORK] == [100, 100, 100]
    capped = scoring.readiness(scores, [critical])
    assert capped.value == scoring.CRITICAL_CAP and not capped.provisional

    high = scored("security", "SEC-RT-X", "high")
    scores = [scoring.dimension(a, run(), [high]) for a in scoring.WEIGHTS]
    assert scoring.readiness(scores, [high]).value == scoring.SECURITY_HIGH_CAP

    partial = [
        scoring.dimension(AgentId.SECURITY, run(), []),
        scoring.dimension(AgentId.PRODUCT, None, []),
    ]
    ready = scoring.readiness(partial, [])
    assert ready.value == 100 and ready.provisional
    assert (
        ready.withheld_reason
        == "Provisional: Product has no score, so this number covers Security only."
    )


def test_priority_shows_its_factors_and_confirmed_findings_lead():
    fix = scored("security", "SEC-RT-CSP-MISSING", "low")
    assert scoring.priority(fix) == {
        "impact": 2,
        "likelihood": 1.0,
        "confidence": 0.9,
        "effort": "small",
        "value": 1.8,
    }
    guess = scored("security", "SEC-RT-HSTS-MISSING", "high", "hypothesis", 0.6)
    slow = scored("product", "PROD-SLOW-LCP", "low", confidence=0.8)
    critical = scored("security", "SEC-X", "critical")
    # The guess scores higher (4 x 0.5 x 0.6 / 1 = 1.2) than the slow page (2 x 1 x 0.8 / 2.5),
    # but a confirmed finding still comes first.
    assert scoring.priority(guess)["value"] > scoring.priority(slow)["value"]
    ordered = sorted([guess, slow, fix, critical], key=scoring.order_key)
    assert ordered == [critical, fix, slow, guess]


# --- the contract -------------------------------------------------------------------------------


def chief(**parts):
    findings = parts.pop("findings")
    return ChiefResult(
        findings=findings,
        evidence=frozenset(parts.pop("evidence", set())),
        readiness=Readiness(rules_version="s1", value=50, provisional=False),
        **parts,
    )


def test_reconciliation_never_raises_a_findings_standing():
    guess, evidence = uuid.uuid4(), uuid.uuid4()
    with pytest.raises(ValidationError, match="cannot raise"):
        chief(
            findings={guess: "hypothesis"},
            evidence={evidence},
            reconciliations=[
                Reconciliation(
                    finding_id=guess,
                    relation="corroborates",
                    outcome="verified",
                    note="n",
                    evidence_ids=[evidence],
                )
            ],
        )
    with pytest.raises(ValidationError, match="must cite the evidence"):
        chief(
            findings={guess: "hypothesis"},
            reconciliations=[
                Reconciliation(
                    finding_id=guess, relation="contradicts", outcome="disputed", note="n"
                )
            ],
        )


def test_scores_and_claims_must_rest_on_real_findings():
    guess = uuid.uuid4()
    score = DimensionScore(
        dimension="security",
        rules_version="s1",
        coverage=1,
        value=80,
        deductions=[Deduction(finding_id=guess, points=20, reason="r")],
    )
    with pytest.raises(ValidationError, match="only verified"):
        chief(findings={guess: "hypothesis"}, scores=[score])
    with pytest.raises(ValidationError, match="unknown finding"):
        chief(findings={}, claims=[SummaryClaim(text="t", finding_ids=[uuid.uuid4()])])
    with pytest.raises(ValidationError):
        SummaryClaim(text="a sentence that cites nothing", finding_ids=[])


def test_the_database_refuses_a_reconciliation_that_raises_standing(user, db, run_audit):
    with site("insecure", token=TOKEN) as (_server, url):
        _, audit_id, _ = audit_live(user, db, run_audit, url)
    audit = db.get(Audit, uuid.UUID(audit_id))
    finding = db.scalar(select(FindingRecord).where(FindingRecord.audit_id == audit.id))
    run_id = db.scalar(
        select(AgentRun.id).where(AgentRun.audit_id == audit.id, AgentRun.agent == "chief")
    )
    db.add(
        FindingReconciliation(
            workspace_id=audit.workspace_id,
            audit_id=audit.id,
            agent_run_id=run_id,
            finding_id=finding.id,
            relation="corroborates",
            previous="hypothesis",
            outcome="verified",
            note="n",
            evidence_ids=[],
        )
    )
    with pytest.raises(IntegrityError, match="never_raises"):
        db.commit()
    db.rollback()


# --- report formats and comparison --------------------------------------------------------------


def test_the_report_prints_to_pdf_without_network(user, db, run_audit):
    app_id = user.create_app()["id"]
    user.upload(app_id, app_zip(VULNERABLE))
    audit_id = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(audit_id)
    response = user.get(f"/audits/{audit_id}/report.pdf")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF") and len(response.content) > 5000
    download = user.get(f"/audits/{audit_id}/report", params={"download": "true"})
    assert "attachment" in download.headers["content-disposition"]
    assert report.check(download.json()) == []
    # Times are UTC whatever offset the database session uses.
    assert download.json()["audit"]["created_at"].endswith("+00:00")
    assert "UTC" in report.to_html(download.json())


def test_unfinished_audits_have_no_report(user):
    app_id = user.create_app()["id"]
    user.upload(app_id, app_zip(CLEAN))
    audit_id = user.post(f"/applications/{app_id}/audits").json()["id"]
    assert user.get(f"/audits/{audit_id}/report").status_code == 409
    assert user.post(f"/audits/{audit_id}/cancel").status_code == 200


def test_comparison_separates_code_changes_from_coverage_changes(user, db, run_audit):
    app_id = user.create_app()["id"]
    source = user.upload(app_id, app_zip(VULNERABLE)).json()
    first = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(first)
    again = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(again)

    same = user.get(f"/audits/{again}/compare/{first}").json()
    assert same["new"] == [] and same["resolved"] == [] and same["unchanged"] > 0
    assert same["before"]["id"] == first and same["readiness"]["change"] == 0

    # The vulnerable code is replaced by the clean version, and the audit runs again.
    assert user.delete(f"/applications/{app_id}/sources/{source['id']}").status_code == 204
    user.upload(app_id, app_zip(CLEAN))
    fixed = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(fixed)
    diff = user.get(f"/audits/{fixed}/compare/{again}").json()
    gone = {f["rule"] for f in diff["resolved"]} | {
        f["rule"] for c in diff["coverage_changes"] for f in c["findings_only_before"]
    }
    assert "SEC-SQL-INJECTION" in gone
    assert diff["new"] == []
    for change in diff["coverage_changes"]:  # a coverage change always says what differed
        assert (
            change["only_before"]
            or change["only_after"]
            or not (change["ran_before"] and change["ran_after"])
        )

    # When a check ran in only one audit, its findings are a coverage change, not a fix.
    security = db.scalar(
        select(AgentRun).where(AgentRun.audit_id == uuid.UUID(fixed), AgentRun.agent == "security")
    )
    first_check = next(c for c in security.coverage if c["performed"])
    security.coverage = [
        {**c, "performed": False, "reason": "skipped"} if c is first_check else c
        for c in security.coverage
    ]
    db.commit()
    diff = user.get(f"/audits/{fixed}/compare/{again}").json()
    assert not [f for f in diff["resolved"] if f["agent"] == "security"]
    [change] = [c for c in diff["coverage_changes"] if c["agent"] == "security"]
    assert change["only_before"] == [first_check["check"]]
    assert "SEC-SQL-INJECTION" in {f["rule"] for f in change["findings_only_before"]}

    other_app = user.create_app()["id"]
    user.upload(other_app, app_zip(CLEAN))
    other = user.post(f"/applications/{other_app}/audits").json()["id"]
    run_audit(other)
    assert user.get(f"/audits/{fixed}/compare/{other}").status_code == 409


def test_the_checker_finds_every_broken_reference(user, run_audit):
    app_id = user.create_app()["id"]
    user.upload(app_id, app_zip(VULNERABLE))
    audit_id = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(audit_id)
    document = user.get(f"/audits/{audit_id}/report").json()
    assert report.check(document) == []
    first = document["findings"][0]
    document["evidence"].pop(first["evidence_ids"][0])
    document["summary"] = [{"text": "Invented.", "finding_ids": [str(uuid.uuid4())]}]
    document["findings"][1]["evidence_ids"] = []
    problems = report.check(document)
    assert any("missing evidence" in p for p in problems)
    assert any("missing finding" in p for p in problems)
    assert any("cites no evidence" in p for p in problems)


def test_printing_reaches_nothing_and_escapes_what_it_prints(monkeypatch):
    with site("insecure") as (server, url):
        page = report.to_html(
            {
                "audit": {
                    "id": "a",
                    "application_name": f"<img src='{url}tracker.png'>",
                    "created_at": "2026-01-01T00:00",
                    "config_version": "m6.0",
                },
                "rules_version": "s1",
                "readiness": None,
                "dimensions": [],
                "summary": [],
                "findings": [],
                "requirements": [],
                "coverage": [],
            }
        )
        assert "<img" not in page and "&lt;img" in page
        pdf = report.to_pdf(page.replace("</body>", f"<img src='{url}pixel.png'></body>"))
        assert pdf.startswith(b"%PDF")
        assert server.requests == []
