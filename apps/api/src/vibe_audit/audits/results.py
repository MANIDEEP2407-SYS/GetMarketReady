"""How test results add up to a status per requirement. Only journeys that ran count."""

from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

EXECUTED = ("passed", "failed", "partially_passed")


class Result(Protocol):
    id: UUID
    kind: str
    requirement_id: UUID | None
    status: str
    reason: str | None


@dataclass
class RequirementStatus:
    id: str
    kind: str
    text: str
    status: str
    reason: str | None
    test_ids: list[UUID]


def requirement_matrix(requirements: list[dict[str, Any]], tests: list[Result]):
    journeys = [t for t in tests if t.kind == "journey"]
    out = []
    for requirement in requirements:
        mine = [t for t in journeys if str(t.requirement_id) == requirement["id"]]
        ran = [t.status for t in mine if t.status in EXECUTED]
        if ran:
            if all(s == "passed" for s in ran):
                status = "passed"
            elif all(s == "failed" for s in ran):
                status = "failed"
            else:
                status = "partially_passed"
            reason = None
        elif mine:
            status, reason = mine[0].status, mine[0].reason
        else:
            status, reason = "not_tested", "No approved journey checks this requirement."
        out.append(
            RequirementStatus(
                requirement["id"],
                requirement["kind"],
                requirement["text"],
                status,
                reason,
                [t.id for t in mine],
            )
        )
    return out
