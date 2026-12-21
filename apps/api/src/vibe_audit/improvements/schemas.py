from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

Prose = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


class CycleInput(BaseModel):
    audit_id: UUID
    finding_ids: list[UUID] = Field(min_length=1, max_length=100)


class FixInput(BaseModel):
    request: Prose


class CycleFindingOut(BaseModel):
    finding: dict[str, Any]
    outcome: str | None
    note: str | None
    followup_finding_ids: list[str]
    evidence_ids: list[str]
    basis: dict[str, Any] | None
    decided_at: datetime | None


class CycleSummary(BaseModel):
    id: UUID
    number: int
    state: str
    baseline_audit_id: UUID
    followup_audit_id: UUID | None
    created_at: datetime
    completed_at: datetime | None
    findings: int
    outcomes: dict[str, int]


class CycleOut(CycleSummary):
    application_id: UUID
    application_name: str
    followup_state: str | None
    # How the fix is made: by the Application Builder for apps it made, otherwise by the person.
    builder_project_id: UUID | None
    builder_state: str | None
    fix_request: str | None
    fix_from_version: int | None
    fix_version: int | None
    fix_requested_at: datetime | None
    suggested_fix: str | None
    changes: dict[str, Any] | None
    chosen: list[CycleFindingOut]
