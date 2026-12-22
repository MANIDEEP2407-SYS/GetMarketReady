from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Prose = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
Feedback = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class ProjectInput(BaseModel):
    name: Name
    prompt: Prose


class PlanAgain(BaseModel):
    feedback: Feedback = ""


class ChangeInput(BaseModel):
    request: Prose
    # The version to change; the latest one when left out.
    from_version: int | None = None


class CheckpointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    number: int
    kind: str
    request: str | None
    summary: str
    files: list[dict[str, Any]]
    sha256: str
    size_bytes: int
    created_at: datetime
    parent_number: int | None = None


class ProjectSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    state: str
    error: str | None
    created_at: datetime
    updated_at: datetime


class ProjectOut(ProjectSummary):
    prompt: str
    plan: dict[str, Any] | None
    plan_approved_at: datetime | None
    budget_usd: Decimal
    spent_usd: Decimal = Decimal(0)
    application_id: UUID | None
    checkpoints: list[CheckpointOut] = []
    max_checkpoints: int = 0


class AuditStarted(BaseModel):
    application_id: UUID
    audit_id: UUID
