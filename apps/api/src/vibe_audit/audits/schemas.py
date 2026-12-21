from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, computed_field, field_validator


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
    scores: dict[str, Any] | None = None  # set by the Chief agent when the audit completes


class EvidenceOut(Orm):
    id: UUID
    method: str
    tool: str
    tool_version: str | None
    summary: str
    locations: list[dict[str, Any]]
    sha256: str
    captured_at: datetime
    files: list[str] = []  # names only; storage keys stay on the server

    @field_validator("files", mode="before")
    @classmethod
    def _names(cls, value: Any) -> list[str]:
        return sorted(value) if isinstance(value, dict) else list(value or [])


class TestResultOut(Orm):
    __test__ = False

    id: UUID
    journey_id: UUID | None
    requirement_id: UUID | None
    kind: str
    name: str
    host: str
    status: str
    actual: str | None
    reason: str | None
    steps: list[dict[str, Any]]
    page_errors: list[str]
    blocked_hosts: list[str]
    evidence_id: UUID | None
    duration_ms: int | None
    files: list[str] = []


class RequirementResult(BaseModel):
    id: UUID
    kind: str
    text: str
    status: str
    reason: str | None
    test_ids: list[UUID]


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
    # Set when the Chief agent compared this finding with other evidence.
    reconciliation: dict[str, Any] | None = None

    @computed_field
    @property
    def basis(self) -> Literal["model_opinion", "measured", "read_from_source"]:
        """What the finding rests on. A model's opinion is labelled as such wherever it shows."""
        methods = {e.method for e in self.evidence}
        if "model_inference" in methods:
            return "model_opinion"
        if methods & {"runtime_observation", "test_execution"}:
            return "measured"
        return "read_from_source"


class PageOut(Orm):
    id: UUID
    url: str
    final_url: str | None
    host: str
    status: str
    reason: str | None
    http_status: int | None
    desktop: dict[str, Any]
    mobile: dict[str, Any]
    violations: list[dict[str, Any]]
    blocked_hosts: list[str]
    evidence_id: UUID | None
    duration_ms: int | None
    files: list[str] = []


class FeatureOut(Orm):
    id: UUID
    requirement_id: UUID | None
    feature: str
    classification: str
    rationale: str
    certainty: float
    needs_user_confirmation: bool
    question: str | None
    evidence_id: UUID
    decision: str | None
    decided_at: datetime | None
    basis: Literal["model_opinion"] = "model_opinion"


class DecisionInput(BaseModel):
    decision: Literal["keep", "remove", "unsure"]
