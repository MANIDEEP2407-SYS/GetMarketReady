from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class Orm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AuditSummary(Orm):
    id: UUID
    application_id: UUID
    state: str
    stage: str | None
    trigger: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None


class RecentAudit(AuditSummary):
    application_name: str
    findings: int


class AgentRunOut(Orm):
    id: UUID
    agent: str
    state: str
    attempt: int
    coverage: list[dict[str, Any]]
    interpretation: dict[str, Any] | None
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ProgressOut(Orm):
    id: int
    agent: str | None
    level: str
    message: str
    at: datetime


class Counts(BaseModel):
    components: int
    connections: int
    findings: int
    model_calls: int
    model_cost_usd: float


class AuditDetail(AuditSummary):
    application_name: str
    snapshot: list[dict[str, Any]]
    profile: dict[str, Any] | None
    budget: dict[str, Any]
    config_version: str
    cancel_requested: bool
    runs: list[AgentRunOut]
    progress: list[ProgressOut]
    counts: Counts


class EvidenceOut(Orm):
    id: UUID
    method: str
    tool: str
    tool_version: str | None
    summary: str
    locations: list[dict[str, Any]]
    sha256: str
    captured_at: datetime


class ComponentOut(Orm):
    id: UUID
    key: str
    kind: str
    name: str
    service: str | None
    observed: str
    detail: dict[str, Any]
    evidence_id: UUID


class EdgeOut(Orm):
    id: UUID
    source_id: UUID
    target_id: UUID
    kind: str
    observed: str
    detail: dict[str, Any]
    evidence_id: UUID


class MapOut(BaseModel):
    components: list[ComponentOut]
    edges: list[EdgeOut]
    evidence: dict[UUID, EvidenceOut]


class FindingOut(Orm):
    id: UUID
    agent: str
    rule: str
    title: str
    description: str
    impact: str
    recommendation: str
    severity: str
    verification: str
    confidence: float
    observation: str
    component_id: UUID | None
    subject: str | None
    evidence: list[EvidenceOut] = []
