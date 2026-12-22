"""What the platform can actually do. The web app renders this instead of hard-coding claims.

Move an entry to AVAILABLE in the same commit that ships the working, tested feature.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

Area = Literal["platform", "audit", "git", "builder"]


class Capability(BaseModel):
    id: str
    area: Area
    name: str
    summary: str
    status: Literal["available", "planned"]
    milestone: int


AVAILABLE: list[tuple[str, Area, str, str, int]] = [
    ("accounts", "platform", "Accounts and roles", "Sessions, workspaces and role checks", 1),
    (
        "intake",
        "platform",
        "Application intake",
        "Public URLs, public GitHub repositories, ZIP archives and documents",
        1,
    ),
    (
        "authorization",
        "platform",
        "Testing authorization",
        "Recorded, expiring and revocable consent per host",
        1,
    ),
    ("activity", "platform", "Activity log", "Append-only record of every change", 1),
    (
        "audits",
        "platform",
        "Background audits",
        "Queued, resumable audit runs with live progress and time limits",
        2,
    ),
    (
        "agent.network",
        "audit",
        "Network and infrastructure agent",
        "Maps endpoints, outbound calls, datastores and third parties from source code; "
        "every node and connection links to the lines that show it",
        2,
    ),
    (
        "model_gateway",
        "platform",
        "Model summaries",
        "Optional plain-language summary of the map, within a per-audit budget; "
        "off unless a model is configured",
        2,
    ),
    (
        "agent.security",
        "audit",
        "Security agent",
        "Security rules over the source, committed secrets and credential files, known "
        "vulnerabilities in pinned dependencies (OSV), and passive read-only checks of live hosts "
        "you authorize and prove you control",
        3,
    ),
    (
        "host_verification",
        "platform",
        "Proof of host control",
        "A token served from your site, checked again before every live check",
        3,
    ),
    (
        "agent.functional",
        "audit",
        "Functional agent",
        "Runs journeys you write or approve in a headless browser against hosts you authorize "
        "and prove you control, with a trace and screenshot for every result; journeys that "
        "type or submit never run against production, and requirements without a journey are "
        "reported as not tested",
        4,
    ),
    (
        "agent.product",
        "audit",
        "Product agent",
        "Measures accessibility rules (axe-core), load timing and phone layout on the same "
        "authorized, verified hosts; a language model's heuristic review and Feature Value "
        "Analysis, when one is configured, are labelled as opinions, and every negative feature "
        "judgement waits for your decision",
        5,
    ),
    (
        "chief",
        "audit",
        "Chief Intelligence Agent",
        "Compares findings across agents, runs one read-only follow-up when they disagree and "
        "marks unsettled ones disputed; scores each dimension with versioned rules, withholding "
        "scores without enough coverage; caps readiness when a serious finding is confirmed",
        6,
    ),
    (
        "report",
        "platform",
        "Reports and version comparison",
        "Prioritised report as a page, JSON and PDF, where every statement resolves to findings "
        "and evidence; compares two audits of one application only where both looked",
        6,
    ),
    (
        "builder",
        "builder",
        "Application builder",
        "A language model plans an app from your description, writes it after you approve the "
        "plan, and changes it when you ask; every version is kept, compared and restorable, and "
        "any version can go through the same audit. Generated code is stored, never run here",
        7,
    ),
    (
        "loop",
        "builder",
        "Improvement loop",
        "You choose findings to fix; the builder writes the fix after you approve the request "
        "(for apps it made), or you change your own code; a re-audit then marks each finding "
        "resolved, not resolved, regressed or not checked, with the evidence behind it",
        8,
    ),
    (
        "workspace.members",
        "platform",
        "Members and quotas",
        "Email invitations, four roles, a switcher between workspaces, and limits on audits, "
        "storage and model spending",
        9,
    ),
    (
        "account.security",
        "platform",
        "Account security",
        "Email confirmation, password reset, two-step sign-in with recovery codes, and a list of "
        "signed-in devices",
        9,
    ),
    (
        "git.ci",
        "git",
        "CI gate",
        "A script and GitHub Action that audit a change and fail it only for new or worse "
        "verified findings. Tested against this server with a real Git repository; not yet run on "
        "GitHub itself",
        9,
    ),
]

PLANNED: list[tuple[str, Area, str, str, int]] = [
    (
        "sandbox",
        "audit",
        "Sandbox runner",
        "Runs submitted code in an isolated container for dynamic tests; needs a container "
        "runtime with gVisor or microVM isolation",
        3,
    ),
    (
        "agent.security.active",
        "audit",
        "Active security tests",
        "Authenticated, payload-based tests against a sandboxed copy of the application",
        3,
    ),
    (
        "agent.network.runtime",
        "audit",
        "Runtime network checks",
        "Captured traffic and passive TLS, header and CORS probes of the live site",
        3,
    ),
    ("local_agent", "audit", "Local testing agent", "Audits an app running on your machine", 4),
    ("git.app", "git", "GitHub App", "Private repositories, history and feature mapping", 2),
    (
        "git.review",
        "git",
        "Pull request review",
        "Targeted audits of pull requests against their base branch; needs the GitHub App",
        6,
    ),
    ("git.fix", "git", "Fix pull requests", "Approved fixes with verification evidence", 8),
    (
        "builder.run",
        "builder",
        "Run and test generated apps",
        "Starts a generated app in an isolated container and runs its journeys; waits on the "
        "isolated container runner",
        7,
    ),
]


def _build(rows, status) -> list[Capability]:
    return [
        Capability(id=i, area=a, name=n, summary=s, status=status, milestone=m)
        for i, a, n, s, m in rows
    ]


CAPABILITIES = _build(AVAILABLE, "available") + _build(PLANNED, "planned")

router = APIRouter(prefix="/capabilities", tags=["capabilities"])


@router.get("")
def list_capabilities() -> list[Capability]:
    return CAPABILITIES
