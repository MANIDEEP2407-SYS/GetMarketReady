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
]

PLANNED: list[tuple[str, Area, str, str, int]] = [
    (
        "agent.network.runtime",
        "audit",
        "Runtime network checks",
        "Captured traffic and passive TLS, header and CORS probes of the live site",
        3,
    ),
    (
        "agent.security",
        "audit",
        "Security agent",
        "SAST, dependency, secret and authorized dynamic testing",
        3,
    ),
    (
        "agent.functional",
        "audit",
        "Functional agent",
        "Tests stated requirements against real behaviour",
        4,
    ),
    (
        "agent.product",
        "audit",
        "User and product agent",
        "Accessibility, journeys and feature value",
        5,
    ),
    (
        "chief",
        "audit",
        "Chief Intelligence Agent",
        "Reconciles findings, scores readiness and writes the report",
        6,
    ),
    ("local_agent", "audit", "Local testing agent", "Audits an app running on your machine", 4),
    ("git.app", "git", "GitHub App", "Private repositories, history and feature mapping", 2),
    ("git.review", "git", "Pull request review", "Targeted audits and version comparison", 6),
    ("git.fix", "git", "Fix pull requests", "Approved fixes with verification evidence", 8),
    ("git.ci", "git", "CI rules", "A GitHub Action that can block on verified findings", 9),
    (
        "builder",
        "builder",
        "Application builder",
        "Creates and changes apps in isolated workspaces",
        7,
    ),
    ("loop", "builder", "Improvement loop", "Applies a fix, re-audits and compares the result", 8),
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
