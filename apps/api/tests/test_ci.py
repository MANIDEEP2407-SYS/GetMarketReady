"""Milestone 9: CI tokens, the gate's verdict, and the script a build runs."""

import http.server
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import uvicorn
from sqlalchemy import select, update

from conftest import make_zip
from vibe_audit.audits.models import Audit, FindingRecord
from vibe_audit.ci.models import CiRun, CiToken
from vibe_audit.core.settings import get_settings
from vibe_audit.identity.models import User

SCRIPT = Path(__file__).parents[3] / "ci-gate" / "gate.py"
COMMIT = "a" * 40

CLEAN = "const jwt = require('jsonwebtoken');\nexport const ok = 1;\n"
# High and verified: may block.
UNVERIFIED = "jwt.verify(token, key, { algorithms: ['none'] });\n"
# High, but only a hypothesis: must never block.
EVAL = "eval(request.body.code);\n"
# Medium and verified.
TLS_OFF = "const agent = new https.Agent({ rejectUnauthorized: false });\n"


def code_of(response):
    return response.json()["error"]["code"]


class Build:
    """A build job: submits code with a token and reads the verdict."""

    def __init__(self, client, token, run_audit):
        self.api, self.run_audit = client(), run_audit
        self.headers = {"Authorization": f"Bearer {token}"}

    def submit(self, files, branch="main", base=None, commit=COMMIT):
        data = {"branch": branch, "commit": commit} | ({"base_branch": base} if base else {})
        return self.api.post(
            "/ci/audits",
            data=data,
            files={"file": ("source.zip", make_zip({k: v.encode() for k, v in files.items()}))},
            headers=self.headers,
        )

    def gate(self, audit_id, threshold="high"):
        return self.api.get(
            f"/ci/audits/{audit_id}/gate?threshold={threshold}", headers=self.headers
        )

    def check(self, files, branch="main", base=None, threshold="high"):
        started = self.submit(files, branch, base)
        assert started.status_code == 201, started.text
        audit_id = started.json()["audit_id"]
        assert self.gate(audit_id).json()["verdict"] is None  # no answer before the audit ends
        self.run_audit(audit_id)
        return self.gate(audit_id, threshold).json()

    def change(self, files, **kw):
        return self.check(files, branch="feature", base="main", **kw)


def new_token(user, app_id, **body):
    made = user.post(f"/applications/{app_id}/ci/tokens", json={"name": "Build"} | body)
    assert made.status_code == 201, made.text
    return made.json()["token"]


@pytest.fixture
def app_id(user):
    return user.create_app()["id"]


@pytest.fixture
def token(user, app_id):
    return new_token(user, app_id)


@pytest.fixture
def build(client, token, run_audit):
    return Build(client, token, run_audit)


# --- the verdict ----------------------------------------------------------------------------------


def test_only_new_verified_findings_block(build):
    assert build.check({"a.js": CLEAN + TLS_OFF})["verdict"] == "recorded"
    same = build.change({"a.js": CLEAN + TLS_OFF, "b.js": CLEAN})
    assert (same["verdict"], same["blocking"], same["other_new"]) == ("pass", [], [])

    opinion = build.change({"a.js": CLEAN + TLS_OFF, "b.js": EVAL})
    assert opinion["verdict"] == "pass" and opinion["blocking"] == []
    assert [(f["severity"], f["verification"]) for f in opinion["other_new"]] == [
        ("high", "hypothesis")
    ]
    # Even at the lowest threshold.
    assert build.change({"a.js": CLEAN + TLS_OFF, "b.js": EVAL}, threshold="low")["verdict"] == (
        "pass"
    )

    bad = build.change({"a.js": CLEAN + TLS_OFF, "b.js": UNVERIFIED})
    assert bad["verdict"] == "fail"
    [finding] = bad["blocking"]
    assert finding["subject"] == "b.js" and finding["why"] == "new in this change"
    assert bad["baseline_commit"] == COMMIT


def test_the_threshold_decides_which_severities_block(build):
    build.check({"a.js": CLEAN})
    started = build.submit({"a.js": CLEAN, "b.js": TLS_OFF}, "feature", "main").json()
    build.run_audit(started["audit_id"])
    verdicts = {
        t: build.gate(started["audit_id"], t).json()["verdict"]
        for t in ("low", "medium", "high", "critical")
    }
    assert verdicts == {"low": "fail", "medium": "fail", "high": "pass", "critical": "pass"}
    assert build.gate(started["audit_id"], "informational").status_code == 422


def test_a_second_case_in_a_file_that_already_had_one_is_seen(build):
    """Findings are identified by rule and file, so this one has no fingerprint of its own."""
    build.check({"a.js": CLEAN + UNVERIFIED})
    moved = build.change({"a.js": "// a new first line\n" + CLEAN + "  " + UNVERIFIED})
    assert moved["verdict"] == "pass"
    second = build.change({"a.js": CLEAN + UNVERIFIED + UNVERIFIED})
    assert second["verdict"] == "fail" and "new or changed" in second["blocking"][0]["why"]
    swapped = build.change({"a.js": CLEAN + UNVERIFIED.replace("token", "other")})
    assert swapped["verdict"] == "fail"


@pytest.mark.parametrize("field, value", [("severity", "medium"), ("verification", "hypothesis")])
def test_a_finding_that_became_worse_blocks(build, db, field, value):
    first = build.submit({"a.js": UNVERIFIED}).json()["audit_id"]
    build.run_audit(first)
    db.execute(
        update(FindingRecord)
        .where(FindingRecord.audit_id == uuid.UUID(first))
        .values({field: value})
    )
    db.commit()
    assert build.change({"a.js": UNVERIFIED})["verdict"] == "fail"


def test_without_a_finished_baseline_there_is_no_pass(build, db):
    # A pull request's own audit is not a baseline, not even from a branch named like the base.
    build.check({"a.js": CLEAN}, branch="main", base="main")
    out = build.change({"a.js": CLEAN})
    assert out["verdict"] == "inconclusive" and "no finished audit of main" in out["reasons"][0]

    failed = build.submit({"a.js": CLEAN}).json()["audit_id"]
    db.execute(
        update(Audit).where(Audit.id == uuid.UUID(failed)).values(state="failed", error="Broke")
    )
    db.commit()
    assert build.gate(failed).json()["verdict"] == "inconclusive"
    assert build.gate(failed).json()["reasons"] == ["The audit did not finish (failed): Broke"]
    assert build.change({"a.js": CLEAN})["verdict"] == "inconclusive"


def test_hiding_code_from_the_audit_is_not_a_pass(build):
    """A file made too large to read could hold anything."""
    build.check({"a.js": CLEAN})
    out = build.change({"a.js": CLEAN, "b.js": UNVERIFIED + "// padding\n" * 200_000})
    assert out["verdict"] == "inconclusive"
    assert any("b.js" in r for r in out["reasons"])


def test_the_baseline_is_fixed_when_the_run_starts(build):
    build.check({"a.js": CLEAN})
    started = build.submit({"a.js": UNVERIFIED}, "feature", "main").json()["audit_id"]
    build.run_audit(started)
    build.check({"a.js": UNVERIFIED})  # main moves on afterwards
    assert build.gate(started).json()["verdict"] == "fail"
    assert build.change({"a.js": UNVERIFIED})["verdict"] == "pass"


# --- tokens ---------------------------------------------------------------------------------------


def test_a_token_is_shown_once_and_reaches_only_its_application(
    user, client, app_id, token, build, run_audit, db
):
    assert token.startswith("vibe_ci_")
    assert token not in user.get(f"/applications/{app_id}/ci").text
    assert not db.scalar(select(CiToken.id).where(CiToken.token_hash == token))
    mine = build.submit({"a.js": CLEAN}).json()["audit_id"]

    other_app = user.create_app()["id"]
    other = Build(client, new_token(user, other_app), run_audit)
    assert other.gate(mine).status_code == 404
    manual = user.create_app()["id"]
    user.upload(manual, make_zip({"a.js": b"1"}))
    audit = user.post(f"/applications/{manual}/audits").json()["id"]
    assert build.gate(audit).status_code == 404

    # It is not a session, and a session is not a token.
    for path in ("/auth/me", "/applications", f"/audits/{mine}", "/workspace"):
        assert build.api.get(path, headers=build.headers).status_code == 401
    assert user.get(f"/ci/audits/{mine}/gate").status_code == 401


@pytest.mark.parametrize("header", ["", "Bearer", "Bearer x", "Bearer vibe_ci_x", "Basic {}"])
def test_other_credentials_are_refused(client, token, run_audit, header):
    build = Build(client, token, run_audit)
    build.headers = {"Authorization": header.format(token)}
    refused = build.submit({"a.js": CLEAN})
    assert refused.status_code == 401 and code_of(refused) == "bad_token"


def test_revoked_and_expired_tokens_stop_working(user, client, app_id, build, run_audit, db):
    [listed] = user.get(f"/applications/{app_id}/ci").json()["tokens"]
    assert user.delete(f"/applications/{app_id}/ci/tokens/{listed['id']}").status_code == 204
    assert build.submit({"a.js": CLEAN}).status_code == 401

    second = Build(client, new_token(user, app_id, days=1), run_audit)
    db.execute(
        update(CiToken)
        .where(CiToken.application_id == uuid.UUID(app_id))
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    db.commit()
    assert second.submit({"a.js": CLEAN}).status_code == 401
    assert user.get(f"/applications/{app_id}/ci").json()["tokens"] == []
    for days in (0, 366):
        body = {"name": "x", "days": days}
        assert user.post(f"/applications/{app_id}/ci/tokens", json=body).status_code == 422


def test_removing_a_member_revokes_the_tokens_they_made(user, client, app_id, run_audit, db):
    admin = client().register()
    from vibe_audit.identity.models import Membership

    workspace = uuid.UUID(user.get("/auth/me").json()["workspace_id"])
    admin_id = db.scalar(select(User.id).where(User.email == admin.email))
    db.add(Membership(workspace_id=workspace, user_id=admin_id, role="admin"))
    db.commit()
    named = {"X-Workspace-Id": str(workspace)}
    made = admin.post(f"/applications/{app_id}/ci/tokens", json={"name": "x"}, headers=named)
    build = Build(client, made.json()["token"], run_audit)
    assert build.submit({"a.js": CLEAN}).status_code == 201
    assert user.delete(f"/workspace/members/{admin_id}").status_code == 204
    assert build.submit({"a.js": CLEAN}).status_code == 401


# --- submitting -----------------------------------------------------------------------------------


def test_a_run_leaves_the_applications_own_sources_alone(user, app_id, build):
    user.post(f"/applications/{app_id}/sources/url", json={"url": "https://shop.example.com"})
    started = build.submit({"a.js": CLEAN}).json()
    build.run_audit(started["audit_id"])  # fails if it probes the live site
    audit = user.get(f"/audits/{started['audit_id']}").json()
    assert (audit["state"], audit["trigger"]) == ("complete", "ci")
    assert [s["kind"] for s in audit["snapshot"]] == ["archive"]
    assert [s["kind"] for s in user.get(f"/applications/{app_id}").json()["sources"]] == ["url"]

    [run] = user.get(f"/applications/{app_id}/ci").json()["runs"]
    assert (run["branch"], run["base_branch"], run["commit_sha"]) == ("main", None, COMMIT)


def test_improvement_cycles_do_not_start_from_a_ci_audit(user, app_id, build):
    audit = build.check({"a.js": UNVERIFIED})["audit_id"]
    [finding] = [
        f for f in user.get(f"/audits/{audit}/findings").json() if f["rule"] == "SEC-JWT-UNVERIFIED"
    ]
    body = {"audit_id": audit, "finding_ids": [finding["id"]]}
    assert code_of(user.post(f"/applications/{app_id}/cycles", json=body)) == "ci_audit"


def test_only_the_latest_submitted_code_is_kept(user, app_id, build, stored_files, db):
    before = stored_files()
    build.check({"a.js": CLEAN})
    first = stored_files() - before
    build.check({"a.js": CLEAN + "//\n"})
    second = stored_files() - before
    assert len([f for f in first]) and not first & second
    rows = db.scalars(select(CiRun).where(CiRun.application_id == uuid.UUID(app_id))).all()
    assert sorted(bool(r.storage_key) for r in rows) == [False, True]
    used = user.get("/workspace").json()["usage"]["storage_bytes"]["used"]
    assert used == sum(r.size_bytes for r in rows) > 0
    assert user.delete(f"/applications/{app_id}").status_code == 204
    assert not stored_files() & second


def test_refused_submissions_leave_nothing_behind(app, build, stored_files):
    before = stored_files()
    assert build.submit({"a.js": CLEAN}, commit="not a commit").status_code == 422
    assert build.submit({"../a.js": CLEAN}).status_code == 422
    settings = get_settings().model_copy(update={"quota_audits_per_day": 0})
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        assert code_of(build.submit({"a.js": CLEAN})) == "quota_reached"
    finally:
        del app.dependency_overrides[get_settings]
    assert stored_files() == before
    assert build.submit({"a.js": CLEAN}).status_code == 201
    busy = build.submit({"a.js": CLEAN})
    assert busy.status_code == 409 and code_of(busy) == "audit_running"
    assert len(stored_files() - before) == 1


# --- the script, against a real server and a real repository -------------------------------------


@pytest.fixture
def server(app):
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    running = uvicorn.Server(config)
    thread = threading.Thread(target=running.run)
    thread.start()
    while not running.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{running.servers[0].sockets[0].getsockname()[1]}"
    running.should_exit = True
    thread.join()


@pytest.fixture
def repository(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()

    def commit(files):
        for name, text in files.items():
            (root / name).parent.mkdir(exist_ok=True)
            (root / name).write_text(text, encoding="utf-8")
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false"]
        for arguments in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x", "--allow-empty"]):
            command = ["git", *who, *arguments]
            subprocess.run(command, cwd=root, check=True, capture_output=True)  # noqa: S603
        return root

    return commit


def gate_script(root, server, token, summary=None, **settings):
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("VIBE_", "GITHUB_"))}
    environment |= {
        "VIBE_SERVER": server,
        "VIBE_TOKEN": token,
        "VIBE_PATH": str(root),
        "VIBE_BRANCH": "main",
        "VIBE_POLL_SECONDS": "0.1",
        "PYTHONIOENCODING": "utf-8",
    }
    if summary:
        environment["GITHUB_STEP_SUMMARY"] = str(summary)
    return subprocess.Popen(  # noqa: S603
        [sys.executable, str(SCRIPT)],
        env=environment | settings,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
    )


def test_the_gate_script_end_to_end(app_id, token, server, repository, run_audit, db, tmp_path):
    def run(files, **settings):
        root = repository(files)
        process = gate_script(root, server, token, tmp_path / "summary.md", **settings)
        deadline = time.monotonic() + 30
        audit_id = None
        while audit_id is None and process.poll() is None and time.monotonic() < deadline:
            db.expire_all()
            audit_id = db.scalar(
                select(Audit.id).where(
                    Audit.application_id == uuid.UUID(app_id), Audit.state == "queued"
                )
            )
            db.rollback()
            time.sleep(0.05)
        if audit_id:
            run_audit(audit_id)
        out, err = process.communicate(timeout=30)
        return process.returncode, out + err

    change = {"VIBE_BRANCH": "feature", "VIBE_BASE_BRANCH": "main"}
    status, out = run({"a.js": CLEAN, ".gitignore": "secret.js\n"}, **change)
    assert status == 1 and "Inconclusive" in out  # nothing to compare with yet
    status, out = run({"a.js": CLEAN}, **change, VIBE_ALLOW_INCONCLUSIVE="true")
    assert status == 0 and "Inconclusive" in out
    status, out = run({"a.js": CLEAN})
    assert status == 0 and "Recorded as the baseline of main." in out
    # An ignored file is not submitted. One marked export-ignore still is.
    status, out = run({"secret.js": UNVERIFIED, "b.js": EVAL}, **change)
    assert status == 0 and "Passed" in out and "Listed, not blocking" in out
    hidden = {".gitattributes": "c.js export-ignore\n", "c.js": UNVERIFIED}
    status, out = run(hidden, **change)
    assert status == 1 and "Blocked" in out and "c.js" in out
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "**Blocked: this change adds verified findings at or above high.**" in summary
    assert "| high, verified |" in summary


def finish(process):
    out, err = process.communicate(timeout=30)
    return process.returncode, out + err


def test_the_gate_script_never_passes_when_it_cannot_run(server, token, repository, tmp_path):
    root = repository({"a.js": CLEAN})
    cases = [
        ({"VIBE_TOKEN": "vibe_ci_wrong"}, "not valid"),
        ({"VIBE_TOKEN": ""}, "VIBE_TOKEN is not set"),
        ({"VIBE_SERVER": "http://audit.example.com"}, "must start with https://"),
        ({"VIBE_SERVER": "http://127.0.0.1:9", "VIBE_TIMEOUT_MINUTES": "0"}, "Gave up waiting"),
        ({"VIBE_PATH": str(tmp_path)}, "git failed"),
        ({"VIBE_ALLOW_INCONCLUSIVE": "true", "VIBE_TOKEN": "vibe_ci_wrong"}, "not valid"),
    ]
    started = [(gate_script(root, server, token, **s), text) for s, text in cases]
    for process, text in started:
        status, out = finish(process)
        assert status == 2 and text in out, out
        assert token not in out


def test_the_gate_script_does_not_follow_redirects(repository):
    seen = []

    class Redirect(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/elsewhere")
            self.end_headers()

        def do_GET(self):
            seen.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass

    away = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=away.serve_forever, daemon=True).start()
    try:
        root = repository({"a.js": CLEAN})
        address = f"http://127.0.0.1:{away.server_port}"
        status, out = finish(gate_script(root, address, "vibe_ci_x"))
    finally:
        away.shutdown()
        away.server_close()
    assert status == 2 and "302" in out and seen == []


def test_text_from_submitted_code_cannot_give_the_build_orders(monkeypatch, tmp_path, capsys):
    """GitHub reads lines that start with :: as commands, and renders the summary as Markdown."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("gate_script", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "s.md"))
    hostile = "a.js\n::add-mask::x | <img src=x> [link](http://evil)"
    finding = {"title": "T", "severity": "high", "verification": "verified", "subject": hostile}
    script.report(
        {
            "verdict": "fail",
            "threshold": "high",
            "branch": "feature",
            "base_branch": "main",
            "baseline_commit": COMMIT,
            "reasons": [hostile],
            "blocking": [finding | {"why": "new in this change"}],
            "other_new": [],
            "url": "http://localhost:3000/audits/x",
        }
    )
    assert not [line for line in capsys.readouterr().out.splitlines() if line.startswith("::")]
    summary = (tmp_path / "s.md").read_text(encoding="utf-8")
    assert r"\<img" in summary and r"\[link\]" in summary and r"\|" in summary
    assert not [line for line in summary.splitlines() if line.startswith("::")]


def test_the_action_passes_values_only_through_the_environment():
    """Expressions inside `run:` are pasted into the script, where a branch name could run code."""
    text = (SCRIPT.parent / "action.yml").read_text(encoding="utf-8")
    [run] = [line for line in text.splitlines() if line.strip().startswith("run:")]
    assert "${{" not in run
    script = SCRIPT.read_text(encoding="utf-8")
    passed = {w.split(":")[0] for w in text.split() if w.startswith("VIBE_")}
    assert {"VIBE_SERVER", "VIBE_TOKEN", "VIBE_BRANCH", "VIBE_BASE_BRANCH"} <= passed
    assert all(f'"{name}"' in script for name in passed), json.dumps(sorted(passed))
