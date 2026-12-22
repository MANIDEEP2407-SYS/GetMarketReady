#!/usr/bin/env python3
"""Submit the tracked files of a Git checkout for an audit, wait for the verdict, and exit.

Needs only Python 3.9 or later and git. Settings come from the environment:

    VIBE_SERVER, VIBE_TOKEN        required
    VIBE_BRANCH                    required; the branch being checked
    VIBE_BASE_BRANCH               the branch to compare with; empty records a baseline
    VIBE_THRESHOLD                 low, medium, high (default) or critical
    VIBE_ALLOW_INCONCLUSIVE        "true" to exit 0 when the comparison could not be made
    VIBE_TIMEOUT_MINUTES           default 30
    VIBE_PATH                      default "."

Exit codes: 0 may go ahead, 1 blocked or inconclusive, 2 the gate itself could not run.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path

POLL_SECONDS = float(os.environ.get("VIBE_POLL_SECONDS", "5"))


class GateError(Exception):
    """The gate could not run. This is never reported as a pass."""


class NoRedirects(urllib.request.HTTPRedirectHandler):
    """Following a redirect would hand the token to another address."""

    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirects)


def setting(name, default=None):
    value = os.environ.get(name, "").strip() or default
    if value is None:
        raise GateError(f"{name} is not set.")
    return value


def server_address():
    address = setting("VIBE_SERVER").rstrip("/")
    parts = urllib.parse.urlsplit(address)
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise GateError("VIBE_SERVER must start with https://, so the token is not sent in clear.")
    return address


def git(path, *arguments):
    try:
        command = ["git", "-C", str(path), *arguments]
        done = subprocess.run(command, capture_output=True, check=True)  # noqa: S603
    except FileNotFoundError:
        raise GateError("git is not installed.") from None
    except subprocess.CalledProcessError as error:
        raise GateError(f"git failed: {error.stderr.decode(errors='replace').strip()}") from None
    return done.stdout


def pack(path, out):
    """Every tracked file. Not `git archive`: a change could hide files from that with
    export-ignore. Links and submodules are named, not followed."""
    skipped, count = [], 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for raw in git(path, "ls-files", "-z").split(b"\0"):
            if not raw:
                continue
            name = os.fsdecode(raw)
            file = path / name
            if file.is_symlink() or not file.is_file():
                skipped.append(name)
                continue
            # A fixed date: some checkouts carry dates before 1980, which ZIP cannot store.
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, file.read_bytes())
            count += 1
    if not count:
        raise GateError(f"No tracked files under {path}.")
    return count, skipped


def multipart(fields, data):
    boundary = uuid.uuid4().hex
    body = bytearray()
    for name, value in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        body += value.encode() + b"\r\n"
    body += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="source.zip"\r\n'
        "Content-Type: application/zip\r\n\r\n"
    ).encode()
    body += data + f"\r\n--{boundary}--\r\n".encode()
    return bytes(body), f"multipart/form-data; boundary={boundary}"


def call(url, token, body=None, content_type=None):
    """(status, decoded reply). Status 0 means the server could not be reached."""
    headers = {"Authorization": f"Bearer {token}", "User-Agent": "vibe-audit-gate"}
    if content_type:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(url, data=body, headers=headers)  # noqa: S310 (server_address)
    try:
        with OPENER.open(request, timeout=120) as reply:
            return reply.status, json.load(reply)
    except urllib.error.HTTPError as error:
        try:
            detail = json.load(error)["error"]
        except (ValueError, KeyError, TypeError):
            detail = {"code": "", "message": f"The server answered {error.code}."}
        return error.code, detail
    except (OSError, ValueError) as error:
        return 0, {"code": "", "message": f"The server could not be reached: {error}"}


def patient(url, token, deadline, *body):
    """Repeat while the server is busy or away, and give up on anything else."""
    while True:
        status, reply = call(url, token, *body)
        if 200 <= status < 300:
            return reply
        busy = status == 409 and reply.get("code") == "audit_running"
        if not (busy or status == 0 or status >= 500):
            raise GateError(f"{reply.get('message')} (HTTP {status})")
        if time.monotonic() >= deadline:
            raise GateError(f"Gave up waiting. {reply.get('message')}")
        time.sleep(POLL_SECONDS)


def one_line(value):
    """Findings quote submitted code, so their text must not start a workflow command."""
    return " ".join(str(value).split())


def markdown(value):
    return re.sub(r"([\\`*_{}\[\]<>|#!])", r"\\\1", one_line(value))


HEADLINES = {
    "pass": "Passed: no new verified finding at or above {threshold}.",
    "fail": "Blocked: this change adds verified findings at or above {threshold}.",
    "inconclusive": "Inconclusive: the change could not be compared with the base branch.",
    "recorded": "Recorded as the baseline of {branch}.",
}


def report(result):
    headline = HEADLINES[result["verdict"]].format(**result)
    lines, page = [headline], [f"### Vibe Audit gate\n\n**{markdown(headline)}**\n"]
    if result["baseline_commit"]:
        compared = f"Compared with {result['base_branch']} at {result['baseline_commit'][:12]}."
        lines.append(compared)
        page.append(markdown(compared) + "\n")
    for reason in result["reasons"]:
        lines.append(f"- {one_line(reason)}")
        page.append(f"- {markdown(reason)}")
    for title, key in (("Blocking", "blocking"), ("Listed, not blocking", "other_new")):
        if not result[key]:
            continue
        lines.append(f"{title}:")
        page.append(f"\n#### {title}\n\n| Severity | Finding | Where | Why |\n|---|---|---|---|")
        for f in result[key]:
            where = f["subject"] or ""
            level = f"{f['severity']}, {f['verification']}"
            lines.append(f"- [{level}] {one_line(f['title'])} ({one_line(where)}): {f['why']}")
            cells = (level, f["title"], where, f["why"])
            page.append("| " + " | ".join(markdown(c) for c in cells) + " |")
    lines.append(f"Full audit: {result['url']}")
    page.append(f"\n[Full audit]({result['url']})\n")
    print("\n".join(lines), flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as out:
            out.write("\n".join(page) + "\n")


def main():
    api = server_address() + "/api/v1/ci/audits"
    token, path = setting("VIBE_TOKEN"), Path(setting("VIBE_PATH", "."))
    threshold = setting("VIBE_THRESHOLD", "high").lower()
    deadline = time.monotonic() + 60 * float(setting("VIBE_TIMEOUT_MINUTES", "30"))
    fields = {
        "branch": setting("VIBE_BRANCH"),
        "commit": git(path, "rev-parse", "HEAD").decode().strip(),
    }
    if base := setting("VIBE_BASE_BRANCH", ""):
        fields["base_branch"] = base

    with tempfile.TemporaryFile() as out:
        count, skipped = pack(path, out)
        out.seek(0)
        body, content_type = multipart(fields, out.read())
    print(f"Submitting {count} tracked files.", flush=True)
    if skipped:
        shown = ", ".join(one_line(s) for s in skipped[:5])
        print(f"Not submitted ({len(skipped)} links or submodules): {shown}", flush=True)
    started = patient(api, token, deadline, body, content_type)
    print(f"Audit started: {started['url']}", flush=True)

    query = urllib.parse.urlencode({"threshold": threshold})
    while True:
        result = patient(f"{api}/{started['audit_id']}/gate?{query}", token, deadline)
        if result["verdict"]:
            break
        if time.monotonic() >= deadline:
            raise GateError(f"The audit is still {result['state']}. See {started['url']}")
        time.sleep(POLL_SECONDS)

    report(result)
    allowed = {"pass", "recorded"}
    if setting("VIBE_ALLOW_INCONCLUSIVE", "false").lower() == "true":
        allowed.add("inconclusive")
    return 0 if result["verdict"] in allowed else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except GateError as error:
        print(f"The gate could not run: {one_line(error)}", file=sys.stderr)
        sys.exit(2)
