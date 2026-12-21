"""Milestone 3 acceptance: planted problems are found, a clean app has no verified highs, and
nothing outside the authorized, verified host is ever contacted."""

import socket
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from conftest import fake_osv
from security_fixtures import (
    ADVISORIES,
    CLEAN,
    EXPECTED_STATIC,
    FAKE_AWS,
    FAKE_STRIPE,
    VULNERABLE,
    app_zip,
    site,
)
from vibe_audit.applications.models import HostVerification, Source, TestAuthorization
from vibe_audit.core.settings import get_settings
from vibe_audit.net.guarded import BlockedAddress, OutOfScope, Prober, guarded_client, make_prober


def start(api, app_id):
    response = api.post(f"/applications/{app_id}/audits")
    assert response.status_code == 201, response.text
    return response.json()["id"]


def security_findings(api, audit_id):
    return [f for f in api.get(f"/audits/{audit_id}/findings").json() if f["agent"] == "security"]


def security_run(api, audit_id):
    audit = api.get(f"/audits/{audit_id}").json()
    return audit, next(r for r in audit["runs"] if r["agent"] == "security")


def uploaded(user, files):
    app_id = user.create_app()["id"]
    assert user.upload(app_id, app_zip(files)).status_code == 201
    return app_id


# --- static checks and dependencies ------------------------------------------------------------


def test_planted_problems_are_found_with_evidence(user, run_audit):
    app_id = uploaded(user, VULNERABLE)
    audit_id = start(user, app_id)
    run_audit(audit_id, osv=fake_osv(ADVISORIES))
    findings = security_findings(user, audit_id)

    static = {
        (f["rule"], f["subject"]) for f in findings if f["rule"] != "SEC-VULNERABLE-DEPENDENCY"
    }
    assert static == EXPECTED_STATIC
    for finding in findings:
        assert finding["evidence"] and finding["evidence"][0]["locations"]
        if finding["verification"] == "hypothesis":
            assert finding["confidence"] <= 0.6

    # The credentials themselves are never stored, in excerpts or anywhere in the response.
    body = user.get(f"/audits/{audit_id}/findings").text
    assert FAKE_STRIPE not in body and FAKE_AWS not in body
    assert "postgres://app:secret" not in body  # .env was never read

    dependencies = {f["subject"]: f for f in findings if f["rule"] == "SEC-VULNERABLE-DEPENDENCY"}
    assert set(dependencies) == {"lodash@4.17.15", "jest@29.0.0", "django@3.2.0"}
    assert dependencies["lodash@4.17.15"]["severity"] == "high"
    assert dependencies["lodash@4.17.15"]["verification"] == "verified"
    assert "4.17.19" in dependencies["lodash@4.17.15"]["recommendation"]
    assert dependencies["jest@29.0.0"]["severity"] == "medium"  # development-only: one lower
    assert dependencies["django@3.2.0"]["severity"] == "medium"
    location = dependencies["lodash@4.17.15"]["evidence"][0]["locations"][0]
    assert (location["path"], location["line"]) == ("server/package-lock.json", 8)


def test_clean_fixture_has_no_verified_highs(user, run_audit):
    app_id = uploaded(user, CLEAN)
    audit_id = start(user, app_id)
    run_audit(audit_id, osv=fake_osv(ADVISORIES))
    findings = security_findings(user, audit_id)
    assert not [
        f
        for f in findings
        if f["verification"] == "verified" and f["severity"] in ("high", "critical")
    ]
    assert findings == []


def test_coverage_says_what_was_not_checked(user, run_audit):
    app_id = uploaded(user, VULNERABLE)
    audit_id = start(user, app_id)
    run_audit(audit_id, osv=fake_osv(ADVISORIES))
    _, run = security_run(user, audit_id)
    coverage = {c["check"]: c for c in run["coverage"]}
    sandbox = coverage["Running the submitted code in a sandbox and testing it dynamically"]
    assert not sandbox["performed"] and "container isolation" in sandbox["reason"]
    assert not coverage["Passive checks of the live site"]["performed"]
    unpinned = next(c for k, c in coverage.items() if k.endswith("api/requirements.txt"))
    assert "1 entries are version ranges" in unpinned["reason"]


def test_vulnerability_database_outage_does_not_fail_the_audit(user, run_audit):
    def down():
        def handler(request):
            raise httpx.ConnectError("down")

        return httpx.Client(transport=httpx.MockTransport(handler), base_url="https://osv.test")

    app_id = uploaded(user, VULNERABLE)
    audit_id = start(user, app_id)
    run_audit(audit_id, osv=down)
    audit, run = security_run(user, audit_id)
    assert audit["state"] == "complete"
    check = "Known vulnerabilities in exactly pinned dependencies (OSV database)"
    reason = next(c["reason"] for c in run["coverage"] if c["check"] == check)
    assert reason.startswith("OSV could not be reached")


def test_only_exact_versions_are_sent_to_the_vulnerability_database(user, run_audit):
    seen: list[str] = []
    app_id = uploaded(user, VULNERABLE)
    run_audit(start(user, app_id), osv=fake_osv(ADVISORIES, seen))
    assert seen[0] == "/v1/querybatch"
    assert set(seen[1:]) == {f"/v1/vulns/{a[0]['id']}" for a in ADVISORIES.values()}


# --- the guarded network layer -------------------------------------------------------------


def test_guard_refuses_hosts_outside_the_scope():
    client, backend = guarded_client({"shop.example.com"})
    prober = Prober(client, backend, min_interval=0)
    with pytest.raises(OutOfScope):
        prober.get("https://elsewhere.example.com/")
    with pytest.raises(httpx.ConnectError):  # the backend refuses too, if the prober is bypassed
        client.get("https://elsewhere.example.com/")
    assert len(backend.refused) == 2


def test_guard_refuses_private_addresses_at_connect_time():
    with site() as (server, _url):
        port = server.server_address[1]
        client, backend = guarded_client({"127.0.0.1", "localhost"})
        for host in ("127.0.0.1", "localhost"):
            with pytest.raises(httpx.ConnectError):
                client.get(f"http://{host}:{port}/")
        assert all("non-public" in r for r in backend.refused)
        assert server.requests == []


def test_guard_checks_what_dns_returns_not_the_name(monkeypatch):
    """A public-looking name that resolves to a private address is refused (DNS rebinding)."""

    def rebinding(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", port))]

    monkeypatch.setattr(socket, "getaddrinfo", rebinding)
    client, _ = guarded_client({"shop.example.com"})
    with pytest.raises(httpx.ConnectError) as error:
        client.get("https://shop.example.com/")
    assert isinstance(error.value.__context__, BlockedAddress) or "non-public" in str(error.value)


def test_prober_is_read_only_and_bounded():
    client, backend = guarded_client({"shop.example.com"})
    prober = Prober(client, backend, max_requests=0, min_interval=0)
    with pytest.raises(ValueError):
        prober.get("https://shop.example.com/", method="POST")


# --- proof of control and live checks ------------------------------------------------------


def loopback_settings(**extra):
    return get_settings().model_copy(
        update={"probe_allow_loopback": True, "probe_min_interval_seconds": 0, **extra}
    )


def live_app(user, db, url, *, authorize=True, verify=True, token="t0ken"):
    """An application whose URL source points at a local server. The API refuses loopback URLs,
    so the rows are written directly, as an authorized and verified host would have them."""
    app_id = user.create_app()["id"]
    workspace_id = uuid.UUID(user.get("/auth/me").json()["workspace_id"])
    application_id = uuid.UUID(app_id)
    db.add(
        Source(
            workspace_id=workspace_id,
            application_id=application_id,
            kind="url",
            label=url,
            locator=url,
            facts={"host": "127.0.0.1"},
        )
    )
    now = datetime.now(UTC)
    if authorize:
        db.add(
            TestAuthorization(
                workspace_id=workspace_id,
                application_id=application_id,
                target_host="127.0.0.1",
                statement_version="test",
                statement="test",
                granted_by_email=user.email,
                granted_at=now,
                expires_at=now + timedelta(days=1),
            )
        )
    if verify:
        db.add(
            HostVerification(
                workspace_id=workspace_id,
                application_id=application_id,
                host="127.0.0.1",
                token=token,
                verified_at=now,
            )
        )
    db.commit()
    return app_id


def probers_for(settings):
    return lambda scope: make_prober(scope, settings)


def test_insecure_live_site_findings_are_observed_at_runtime(user, db, run_audit):
    settings = loopback_settings()
    with site("insecure", token="t0ken") as (server, url):
        app_id = live_app(user, db, url)
        audit_id = start(user, app_id)
        run_audit(
            audit_id,
            probers=probers_for(settings),
            probe_allow_loopback=True,
            probe_min_interval_seconds=0,
        )
        requests = list(server.requests)
    findings = {f["rule"]: f for f in security_findings(user, audit_id)}
    assert {
        "SEC-RT-CSP-MISSING",
        "SEC-RT-FRAMING-ALLOWED",
        "SEC-RT-NOSNIFF-MISSING",
        "SEC-RT-COOKIE-FLAGS",
        "SEC-RT-CORS-REFLECT",
        "SEC-RT-EXPOSED-GIT",
        "SEC-RT-EXPOSED-ENV",
        "SEC-RT-VERSION-DISCLOSED",
    } <= set(findings)
    for finding in findings.values():
        if finding["rule"].startswith("SEC-RT-"):
            assert finding["observation"] == "runtime" and finding["verification"] == "verified"
            assert finding["evidence"][0]["method"] == "runtime_observation"
    assert findings["SEC-RT-EXPOSED-ENV"]["severity"] == "critical"
    assert "DB_PASSWORD" not in user.get(f"/audits/{audit_id}/findings").text
    # Read-only and bounded: only GET/HEAD, only the fixed list of paths.
    assert {method for method, _ in requests} <= {"GET", "HEAD"}
    assert {path for _, path in requests} <= {
        "/",
        "/.well-known/vibe-audit.txt",
        "/.git/HEAD",
        "/.env",
    }
    assert len(requests) <= settings.probe_max_requests


def test_clean_live_site_has_no_findings(user, db, run_audit):
    settings = loopback_settings()
    with site("clean", token="t0ken") as (_, url):
        app_id = live_app(user, db, url)
        audit_id = start(user, app_id)
        run_audit(
            audit_id,
            probers=probers_for(settings),
            probe_allow_loopback=True,
            probe_min_interval_seconds=0,
        )
    assert security_findings(user, audit_id) == []


@pytest.mark.parametrize(
    ("authorize", "verify", "served_token", "reason"),
    [
        (False, True, "t0ken", "not authorized"),
        (True, False, "t0ken", "has not been proven"),
        (True, True, "other", "does not contain the verification line"),
    ],
)
def test_unauthorized_or_unproven_hosts_are_never_probed(
    user, db, run_audit, authorize, verify, served_token, reason
):
    settings = loopback_settings()
    with site("insecure", token=served_token) as (server, url):
        app_id = live_app(user, db, url, authorize=authorize, verify=verify)
        audit_id = start(user, app_id)
        run_audit(
            audit_id,
            probers=probers_for(settings),
            probe_allow_loopback=True,
            probe_min_interval_seconds=0,
        )
        paths = [path for _, path in server.requests]
    assert set(paths) <= {"/.well-known/vibe-audit.txt"}  # at most the proof itself
    _, run = security_run(user, audit_id)
    reasons = " ".join(c["reason"] or "" for c in run["coverage"])
    assert reason in reasons
    assert not [f for f in security_findings(user, audit_id) if f["rule"].startswith("SEC-RT-")]


def test_redirects_to_other_hosts_are_refused_and_reported(user, db, run_audit):
    settings = loopback_settings()
    with site("insecure", token="t0ken", redirect_to="https://evil.example.com/") as (_, url):
        app_id = live_app(user, db, url)
        audit_id = start(user, app_id)
        run_audit(
            audit_id,
            probers=probers_for(settings),
            probe_allow_loopback=True,
            probe_min_interval_seconds=0,
        )
    _, run = security_run(user, audit_id)
    refused = [c for c in run["coverage"] if c["check"] == "Request to evil.example.com"]
    assert refused and "out of scope" in refused[0]["reason"]


def test_proof_of_control_through_the_api(user, db, app):
    from vibe_audit.applications.routes import get_probers

    with site("clean", token=None) as (_server, url):
        app_id = live_app(user, db, url, authorize=False, verify=False)
        started = user.post(
            f"/applications/{app_id}/verifications", json={"target_host": "127.0.0.1"}
        )
        assert started.status_code == 201
        verification = started.json()
        assert verification["line"] == f"vibe-audit-verification={verification['token']}"
        settings = loopback_settings()
        app.dependency_overrides[get_probers] = lambda: probers_for(settings)
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            check = f"/applications/{app_id}/verifications/{verification['id']}/check"
            failed = user.post(check).json()
            assert failed["verified_at"] is None and "returned HTTP 404" in failed["last_error"]
            assert user.post(check).status_code == 429  # one check every few seconds

            db.execute(
                HostVerification.__table__.update()
                .where(HostVerification.id == uuid.UUID(verification["id"]))
                .values(last_checked_at=None)
            )
            db.commit()
        finally:
            del app.dependency_overrides[get_probers]
            del app.dependency_overrides[get_settings]
    with site("clean", token=verification["token"]) as (_, url2):
        # Same application; point its source at the server that now serves the token.
        db.execute(
            Source.__table__.update()
            .where(Source.application_id == uuid.UUID(app_id))
            .values(locator=url2, label=url2)
        )
        db.commit()
        app.dependency_overrides[get_probers] = lambda: probers_for(settings)
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            passed = user.post(check).json()
        finally:
            del app.dependency_overrides[get_probers]
            del app.dependency_overrides[get_settings]
    assert passed["verified_at"] and passed["last_error"] is None
    actions = [e["action"] for e in user.get("/activity").json()["items"]]
    assert "host.verified" in actions and "host.verification_started" in actions


def test_verification_needs_a_submitted_host(user):
    app_id = user.create_app()["id"]
    response = user.post(f"/applications/{app_id}/verifications", json={"target_host": "a.b.com"})
    assert response.status_code == 422


def test_loopback_probing_is_refused_in_production():
    from vibe_audit.core.settings import Settings

    with pytest.raises(ValueError):
        Settings(
            environment="production",
            allowed_origins=["https://app.example.com"],
            probe_allow_loopback=True,
        )


def test_upgrade_advice_is_the_nearest_stable_fix_for_every_advisory():
    from vibe_audit.analysis.dependencies import Advisory, upgrade_target
    from vibe_audit.contracts import Severity

    def adv(*fixed):
        return Advisory("X", (), "x", Severity.LOW, True, fixed)

    # A pre-release of the next major is not advice; the stable fix on this line is.
    assert upgrade_target("7.23.6", [adv("7.26.10", "8.0.0-rc.6")]) == ("7.26.10", False)
    # Two advisories: the version that fixes both.
    assert upgrade_target("3.1.2", [adv("3.1.3", "5.1.7"), adv("3.1.5")]) == ("3.1.5", False)
    assert upgrade_target("1.0.0", [adv("1.0.1"), adv()]) == ("1.0.1", True)
    assert upgrade_target("1.0.0", [adv()]) == (None, True)


def test_rules_skip_comparisons_and_minified_bundles():
    from vibe_audit.analysis import sast
    from vibe_audit.analysis.sources import SourceFile

    files = [
        SourceFile("src/a.ts", "if (el.innerHTML === value) {}\nel.innerHTML = html;\n"),
        SourceFile("assets/lib.min.js", "a.innerHTML=b;eval(c)\n"),
    ]
    assert [(h.rule, h.path, h.line) for h in sast.scan("s", files)] == [
        ("SEC-RAW-HTML", "src/a.ts", 2)
    ]


def test_certificate_check_refuses_mixed_addresses_and_survives_bad_names(monkeypatch):
    import socket

    from vibe_audit.analysis import probes

    def mixed(host, port, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.215.14", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", mixed)
    assert probes.certificate("a.example", 443, allow_loopback=False) == (
        None,
        "the host resolves to a non-public address",
    )

    def missing(host, port, **kwargs):
        raise socket.gaierror("no such name")

    monkeypatch.setattr(socket, "getaddrinfo", missing)
    assert probes.certificate("a.example", 443, allow_loopback=False)[1] == (
        "the host name could not be resolved"
    )


def test_every_token_shape_the_rules_know_is_also_redacted():
    from vibe_audit.analysis import sast
    from vibe_audit.analysis.redact import REDACTED, redact

    samples = {
        "stripe": "sk_live_" + "a" * 24,
        "openai": "sk-proj-" + "b" * 40,
        "github": "ghp_" + "c" * 36,
        "github fine-grained": "github_pat_" + "d" * 62,
        "aws": "AKIA" + "E" * 16,
        "slack": "xoxb-" + "1" * 24,
        "private key": "-----BEGIN " + "PRIVATE KEY-----",
        "google": "AIza" + "F" * 35,
    }
    assert len(samples) == len(sast._TOKENS)
    for name, token in samples.items():
        line = f'client.use("{token}")'
        assert any(p.search(line) for p in sast._TOKENS), name
        assert token not in redact(line) and REDACTED in redact(line), name


def test_a_credential_line_is_withheld_even_if_redaction_misses_it(monkeypatch):
    from vibe_audit.analysis import sast
    from vibe_audit.analysis.sources import SourceFile

    monkeypatch.setattr(sast, "redact", lambda text: text)
    token = "AIza" + "G" * 35
    [hit] = sast.scan("s", [SourceFile("src/maps.js", f'loadMaps("{token}");\n')])
    assert hit.rule == "SEC-SECRET-TOKEN"
    assert token not in hit.excerpt
    assert hit.excerpt == "[line withheld: it contains the credential]"


def test_version_ranges_are_counted_not_looked_up():
    from vibe_audit.analysis import dependencies
    from vibe_audit.analysis.sources import SourceFile

    requirements = "flask==3.0.0\nurllib3>=1.26\nidna~=3.4\nrequests<=2.31\ncertifi\n"
    found = dependencies.collect("s", [SourceFile("requirements.txt", requirements)])
    assert [(p.name, p.version) for p in found.packages] == [("flask", "3.0.0")]
    assert found.unpinned == {"requirements.txt": 4}


def test_the_contract_stops_security_findings_backed_only_by_inference(
    user, run_audit, monkeypatch
):
    """The Security agent validates its whole result, as the Network agent does, before saving."""
    from vibe_audit.analysis import sast
    from vibe_audit.audits import pipeline
    from vibe_audit.contracts import EvidenceMethod

    original = pipeline.Pipeline.evidence

    def inferred(self, tool, *args, **kwargs):
        if tool == sast.TOOL:
            kwargs["method"] = EvidenceMethod.MODEL_INFERENCE
        return original(self, tool, *args, **kwargs)

    monkeypatch.setattr(pipeline.Pipeline, "evidence", inferred)
    app_id = uploaded(user, VULNERABLE)
    audit_id = start(user, app_id)
    run_audit(audit_id, osv=fake_osv(ADVISORIES))
    assert user.get(f"/audits/{audit_id}").json()["state"] == "failed"
    assert security_findings(user, audit_id) == []
