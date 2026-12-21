"""The Functional agent: journeys, the browser runner, its egress proxy and what it may claim."""

import dataclasses
import json
import uuid

import httpx
import pytest
from sqlalchemy import select, update

from conftest import FakeProvider, make_zip, real_browser
from functional_fixtures import ADD_TO_CART, CHECKOUT_FLOW, READ_ONLY, SIGN_IN, shop
from security_fixtures import live_app, loopback_settings, probers_for
from vibe_audit.analysis import journeys
from vibe_audit.applications.models import Journey
from vibe_audit.audits.models import Audit
from vibe_audit.net.egress_proxy import EgressProxy

FEATURES = ["Customers can sign in", "Customers can check out", "Customers can track orders"]


# --- the journey language ---------------------------------------------------------------------


def test_a_journey_script_parses_into_steps():
    parsed = journeys.parse(SIGN_IN)
    assert parsed.errors == []
    assert [s.action for s in parsed.steps] == [
        "goto",
        "fill",
        "fill",
        "click",
        "expect_text",
        "expect_url",
    ]
    fill = parsed.steps[1]
    assert (fill.target, fill.value, fill.line) == ("Email", "tester@example.com", 3)
    assert parsed.writes
    assert journeys.from_dicts([s.as_dict() for s in parsed.steps]) == parsed.steps


def test_only_navigation_and_expectations_count_as_read_only():
    assert not journeys.parse(READ_ONLY).writes  # 'click link' only navigates
    assert journeys.parse(ADD_TO_CART).writes
    assert journeys.parse('go to /\npress "Enter"').writes


@pytest.mark.parametrize(
    ("script", "message"),
    [
        ("", "no steps"),
        ('click "Buy"', "first step must be 'go to"),
        ("go to /\nmake coffee", "Line 2: not understood"),
        ('go to /\npress "Hyper"', "Line 2"),
        ("go to ftp://example.com/", "Line 1"),
        ("go to /\n" + 'expect text "x"\n' * 40, "At most 40 steps"),
    ],
)
def test_invalid_scripts_are_refused_with_the_line(script, message):
    assert any(message in e for e in journeys.parse(script).errors)


# --- the egress proxy -------------------------------------------------------------------------


def _through(proxy, url):
    with httpx.Client(proxy=proxy.url, trust_env=False, timeout=5) as client:
        return client.get(url)


def test_the_proxy_only_forwards_to_hosts_in_scope():
    # 'localhost' and 127.0.0.1 reach the same server: only the name in scope is forwarded.
    with shop() as (server, base), EgressProxy({"localhost"}, allow_loopback=True) as proxy:
        port = server.server_address[1]
        assert _through(proxy, f"http://localhost:{port}/products").status_code == 200
        assert _through(proxy, f"{base}/checkout").status_code == 403
        requests = list(server.requests)
    assert requests == [("GET", "/products")]
    assert proxy.log.allowed == 1
    assert proxy.log.refused == ["127.0.0.1: not in scope"]


def test_the_proxy_refuses_private_addresses_even_in_scope():
    with shop() as (server, base), EgressProxy({"127.0.0.1"}, allow_loopback=False) as proxy:
        assert _through(proxy, f"{base}/").status_code == 403
        requests = list(server.requests)
    assert requests == []
    assert proxy.log.refused and proxy.log.allowed == 0


# --- journeys through the API -----------------------------------------------------------------


def add_journey(user, app_id, name, script, requirement_id=None):
    body = {"name": name, "script": script, "requirement_id": requirement_id}
    response = user.post(f"/applications/{app_id}/journeys", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def with_requirements(user, app_id, **fields):
    body = {"name": "Shop", "description": "Sells things", "expected_features": FEATURES}
    response = user.put(f"/applications/{app_id}", json=body | fields)
    assert response.status_code == 200, response.text
    return {r["text"]: r["id"] for r in response.json()["requirements"]}


def test_journeys_are_validated_and_listed_with_the_application(user):
    app_id = user.create_app()["id"]
    requirements = with_requirements(user, app_id)

    bad = user.post(
        f"/applications/{app_id}/journeys", json={"name": "Bad", "script": "go to /\nfly away"}
    )
    assert bad.status_code == 422 and "Line 2" in bad.text
    stranger = user.post(
        f"/applications/{app_id}/journeys",
        json={"name": "X", "script": "go to /", "requirement_id": str(uuid.uuid4())},
    )
    assert stranger.status_code == 422

    journey = add_journey(user, app_id, "Browse", READ_ONLY, requirements[FEATURES[0]])
    assert (journey["status"], journey["origin"], journey["writes"]) == ("approved", "user", False)
    edited = user.put(
        f"/applications/{app_id}/journeys/{journey['id']}",
        json={"name": "Cart", "script": ADD_TO_CART},
    ).json()
    assert edited["writes"] and edited["requirement_id"] is None
    assert [j["name"] for j in user.get(f"/applications/{app_id}").json()["journeys"]] == ["Cart"]
    assert user.delete(f"/applications/{app_id}/journeys/{journey['id']}").status_code == 204
    assert user.get(f"/applications/{app_id}").json()["journeys"] == []


# --- running against a live application -------------------------------------------------------


def run_live(user, db, run_audit, url, app_id, **overrides):
    settings = loopback_settings()
    audit_id = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(
        audit_id,
        probers=probers_for(settings),
        browsers=overrides.pop("browsers", None) or real_browser(),
        probe_allow_loopback=True,
        probe_min_interval_seconds=0,
        **overrides,
    )
    audit = user.get(f"/audits/{audit_id}").json()
    assert audit["state"] == "complete", audit
    return audit_id, audit


def shop_with_journeys(user, db, url):
    app_id = live_app(user, db, url)
    requirements = with_requirements(user, app_id)
    add_journey(user, app_id, "Sign in", SIGN_IN, requirements[FEATURES[0]])
    add_journey(user, app_id, "Add to cart", ADD_TO_CART)
    add_journey(user, app_id, "Check out", CHECKOUT_FLOW, requirements[FEATURES[1]])
    add_journey(user, app_id, "Browse", READ_ONLY)
    return app_id


def functional(audit):
    return next(r for r in audit["runs"] if r["agent"] == "functional")


def test_exactly_the_broken_flow_fails_with_a_trace(user, db, run_audit):
    """Milestone 4 acceptance: one deliberately broken flow, reported as the only failure."""
    with shop() as (server, url):
        app_id = shop_with_journeys(user, db, url)
        audit_id, audit = run_live(user, db, run_audit, url, app_id)
        requests = list(server.requests)

    tests = user.get(f"/audits/{audit_id}/tests").json()
    statuses = {t["name"]: t["status"] for t in tests if t["kind"] == "journey"}
    assert statuses == {
        "Sign in": "passed",
        "Add to cart": "passed",
        "Check out": "failed",
        "Browse": "passed",
    }
    page = next(t for t in tests if t["kind"] == "page_load")
    assert page["status"] == "passed"
    # Only the page's own beacon is reported, not the browser's background traffic.
    assert [h.split(":")[0] for h in page["blocked_hosts"]] == ["localhost"]
    browse = next(t for t in tests if t["name"] == "Browse")
    assert [h.split(":")[0] for h in browse["blocked_hosts"]] == ["localhost"]  # seen again

    failed = next(t for t in tests if t["name"] == "Check out")
    assert "did not appear" in failed["actual"] and "Order confirmed" in failed["actual"]
    assert [s["status"] for s in failed["steps"]] == ["passed", "passed", "failed"]
    assert sorted(failed["files"]) == ["screenshot", "trace"]
    base = f"/audits/{audit_id}/evidence/{failed['evidence_id']}/files"
    trace = user.get(f"{base}/trace")
    assert trace.status_code == 200 and trace.content[:2] == b"PK"
    assert trace.headers["content-type"] == "application/zip"
    assert user.get(f"{base}/screenshot").content[:4] == b"\x89PNG"
    assert user.get(f"{base}/passwords").status_code == 404

    findings = user.get(f"/audits/{audit_id}/findings").json()
    mine = [f for f in findings if f["agent"] == "functional"]
    assert [(f["rule"], f["title"]) for f in mine] == [
        ("FUNC-JOURNEY-FAILED", "Journey failed: Check out")
    ]
    assert mine[0]["verification"] == "verified" and mine[0]["observation"] == "runtime"
    assert mine[0]["evidence"][0]["method"] == "test_execution"

    matrix = {r["text"]: r for r in user.get(f"/audits/{audit_id}/requirements").json()}
    assert matrix[FEATURES[0]]["status"] == "passed"
    assert matrix[FEATURES[1]]["status"] == "failed"
    assert matrix[FEATURES[2]]["status"] == "not_tested"
    coverage = {c["check"]: c for c in functional(audit)["coverage"]}
    drafting = next(c for k, c in coverage.items() if k.startswith("Journeys drafted"))
    assert not drafting["performed"] and "no language model" in drafting["reason"]
    assert ("POST", "/api/orders") in requests


def test_every_journey_passes_once_the_flow_is_fixed(user, db, run_audit):
    with shop(checkout_works=True) as (_, url):
        app_id = shop_with_journeys(user, db, url)
        audit_id, _ = run_live(user, db, run_audit, url, app_id)
    tests = user.get(f"/audits/{audit_id}/tests").json()
    assert {t["status"] for t in tests} == {"passed"}
    findings = user.get(f"/audits/{audit_id}/findings").json()
    assert not [f for f in findings if f["agent"] == "functional"]


def test_journeys_that_write_never_run_against_production(user, db, run_audit):
    with shop() as (server, url):
        app_id = shop_with_journeys(user, db, url)
        with_requirements(user, app_id, environment="production")
        audit_id, _ = run_live(user, db, run_audit, url, app_id)
        requests = list(server.requests)
    tests = {t["name"]: t for t in user.get(f"/audits/{audit_id}/tests").json()}
    assert tests["Browse"]["status"] == "passed"
    for name in ("Sign in", "Add to cart", "Check out"):
        assert tests[name]["status"] == "not_tested"
        assert "production" in tests[name]["reason"]
    # Nothing was submitted. (The Product agent still loads pages such as /checkout to measure
    # them; loading a page is read-only.)
    assert not [r for r in requests if r[0] == "POST"]
    assert ("GET", "/account") not in requests  # reached only by submitting the sign-in form


@pytest.mark.parametrize(
    ("authorize", "verify", "token", "reason"),
    [
        (False, True, "t0ken", "not authorized"),
        (True, False, "t0ken", "not been proven"),
        (True, True, "wrong", "Proof of control failed"),
    ],
)
def test_no_browser_opens_without_consent_and_proof(
    user, db, run_audit, authorize, verify, token, reason
):
    opened = []

    def browsers(base):
        opened.append(base)
        raise RuntimeError("must not open")

    with shop() as (server, url):
        app_id = live_app(user, db, url, authorize=authorize, verify=verify, token=token)
        with_requirements(user, app_id)
        add_journey(user, app_id, "Browse", READ_ONLY)
        audit_id, audit = run_live(user, db, run_audit, url, app_id, browsers=browsers)
        requests = list(server.requests)
    assert opened == []
    assert set(requests) <= {("GET", "/.well-known/vibe-audit.txt")}
    [test] = user.get(f"/audits/{audit_id}/tests").json()
    assert test["status"] == "not_tested" and test["evidence_id"] is None
    coverage = functional(audit)["coverage"]
    assert any(reason in (c["reason"] or "") for c in coverage)


# --- drafts by a language model ---------------------------------------------------------------


class DraftingProvider(FakeProvider):
    """Answers journey-drafting requests with drafts; anything else gets the default text."""

    def __init__(self, drafts):
        super().__init__(json.dumps({"summary": "A shop.", "components": []}))
        self.drafts = json.dumps({"journeys": drafts})

    def send(self, **request):
        reply = super().send(**request)
        if "draft browser journeys" in request["system"] + request["user"]:
            return dataclasses.replace(reply, text=self.drafts)
        return reply


def test_model_drafts_are_saved_for_review_and_never_run(user, db, run_audit):
    app_id = user.create_app()["id"]
    requirements = with_requirements(user, app_id)
    user.upload(app_id, make_zip({"server.js": b'app.get("/health", ok);\n'}))
    provider = DraftingProvider(
        [
            {"requirement": "r1", "name": "Sign in", "script": SIGN_IN},
            {"requirement": "r2", "name": "Nonsense", "script": "teleport to checkout"},
            {"requirement": "r9", "name": "Unknown", "script": "go to /"},
        ]
    )
    first = user.post(f"/applications/{app_id}/audits").json()["id"]
    db.execute(update(Audit).where(Audit.id == uuid.UUID(first)).values(budget={"model_usd": 1}))
    db.commit()
    run_audit(first, provider=provider)

    drafted = db.scalars(select(Journey).where(Journey.application_id == uuid.UUID(app_id))).all()
    assert [(j.name, j.status, j.origin) for j in drafted] == [("Sign in", "draft", "model")]
    assert str(drafted[0].requirement_id) == requirements[FEATURES[0]]
    sent = next(c for c in provider.calls if "draft browser journeys" in c["system"] + c["user"])
    assert "<untrusted_data>" in sent["user"] and requirements[FEATURES[0]] not in sent["user"]

    second = user.post(f"/applications/{app_id}/audits").json()["id"]
    assert db.get(Audit, uuid.UUID(second)).inputs["journeys"] == []  # drafts are not pinned
    assert user.post(f"/audits/{second}/cancel").status_code == 200

    approved = user.post(f"/applications/{app_id}/journeys/{drafted[0].id}/approve").json()
    assert approved["status"] == "approved"
    third = user.post(f"/applications/{app_id}/audits").json()["id"]
    db.expire_all()
    assert [j["name"] for j in db.get(Audit, uuid.UUID(third)).inputs["journeys"]] == ["Sign in"]


def test_the_runner_will_not_leave_the_tested_host():
    with shop() as (server, base):
        other = f"http://localhost:{server.server_address[1]}/products"
        with real_browser()(base) as runner:
            run = runner.run(journeys.parse(f"go to {other}").steps)
        requests = list(server.requests)
    assert run.status == "blocked" and "not on the tested host" in run.reason
    assert ("GET", "/products") not in requests
