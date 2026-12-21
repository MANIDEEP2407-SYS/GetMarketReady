from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from vibe_audit.core.database import Base

ACTIVE_STATES = ("queued", "running")


class Audit(Base):
    __tablename__ = "audits"
    __table_args__ = (
        UniqueConstraint("id", "workspace_id", name="uq_audits_id_workspace_id"),
        ForeignKeyConstraint(
            ["application_id", "workspace_id"],
            ["applications.id", "applications.workspace_id"],
            ondelete="CASCADE",
            name="fk_audits_application",
        ),
        CheckConstraint(
            "state in ('queued','running','complete','failed','cancelled')", name="state_valid"
        ),
        # One audit at a time per application.
        Index(
            "uq_audits_one_active",
            "application_id",
            unique=True,
            postgresql_where=text("state in ('queued','running')"),
        ),
        Index("ix_audits_application_id_created_at", "application_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    application_id: Mapped[UUID]
    trigger: Mapped[str] = mapped_column(String(16), default="manual")
    state: Mapped[str] = mapped_column(String(16), default="queued")
    stage: Mapped[str | None] = mapped_column(String(24))
    snapshot: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # Requirements, approved journeys and the environment, pinned when the audit starts.
    inputs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    profile: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Written by the Chief agent: rules version, readiness and per-dimension scores.
    scores: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    budget: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    config_version: Mapped[str] = mapped_column(String(16))
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def _audit_fk(table: str) -> ForeignKeyConstraint:
    """Every audit output sits in the same workspace as its audit."""
    return ForeignKeyConstraint(
        ["audit_id", "workspace_id"],
        ["audits.id", "audits.workspace_id"],
        ondelete="CASCADE",
        name=f"fk_{table}_audit",
    )


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        _audit_fk("agent_runs"),
        CheckConstraint(
            "state in ('queued','running','complete','failed','cancelled','skipped')",
            name="state_valid",
        ),
        Index("ix_agent_runs_audit_id", "audit_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID]
    agent: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16), default="queued")
    attempt: Mapped[int] = mapped_column(default=0)
    coverage: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    interpretation: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditProgress(Base):
    """What the worker actually did, written as it happens."""

    __tablename__ = "audit_progress"
    __table_args__ = (_audit_fk("audit_progress"), Index("ix_audit_progress_audit_id", "audit_id"))

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID]
    agent: Mapped[str | None] = mapped_column(String(16))
    level: Mapped[str] = mapped_column(String(8), default="info")
    message: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EvidenceRecord(Base):
    __tablename__ = "evidence"
    __table_args__ = (
        _audit_fk("evidence"),
        UniqueConstraint("id", "audit_id", name="uq_evidence_id_audit_id"),
        CheckConstraint(
            "method in ('static_analysis','runtime_observation','test_execution',"
            "'model_inference')",
            name="method_valid",
        ),
        Index("ix_evidence_audit_id", "audit_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID]
    agent_run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"))
    method: Mapped[str] = mapped_column(String(24))
    tool: Mapped[str] = mapped_column(String(64))
    tool_version: Mapped[str | None] = mapped_column(String(32))
    summary: Mapped[str] = mapped_column(Text)
    locations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    sha256: Mapped[str] = mapped_column(String(64))
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Stored files behind this evidence (a trace, a screenshot): name -> {key, bytes, sha256}.
    files: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


def _evidence_fk(table: str) -> ForeignKeyConstraint:
    # Evidence must belong to the same audit as what cites it.
    return ForeignKeyConstraint(
        ["evidence_id", "audit_id"],
        ["evidence.id", "evidence.audit_id"],
        ondelete="CASCADE",
        name=f"fk_{table}_evidence",
    )


class Component(Base):
    __tablename__ = "components"
    __table_args__ = (
        _audit_fk("components"),
        _evidence_fk("components"),
        UniqueConstraint("audit_id", "key", name="uq_components_audit_id_key"),
        UniqueConstraint("id", "audit_id", name="uq_components_id_audit_id"),
        CheckConstraint(
            "kind in ('page','service','endpoint','datastore','external')", name="kind_valid"
        ),
        CheckConstraint("observed in ('static','runtime')", name="observed_valid"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID]
    key: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(300))
    service: Mapped[str | None] = mapped_column(String(200))
    observed: Mapped[str] = mapped_column(String(8), default="static")
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    evidence_id: Mapped[UUID]


class ComponentEdge(Base):
    __tablename__ = "component_edges"
    __table_args__ = (
        _audit_fk("component_edges"),
        _evidence_fk("component_edges"),
        ForeignKeyConstraint(
            ["source_id", "audit_id"],
            ["components.id", "components.audit_id"],
            ondelete="CASCADE",
            name="fk_component_edges_source",
        ),
        ForeignKeyConstraint(
            ["target_id", "audit_id"],
            ["components.id", "components.audit_id"],
            ondelete="CASCADE",
            name="fk_component_edges_target",
        ),
        UniqueConstraint("source_id", "target_id", "kind", name="uq_component_edges_pair"),
        CheckConstraint("kind in ('calls','uses','calls_external')", name="kind_valid"),
        CheckConstraint("observed in ('static','runtime')", name="observed_valid"),
        Index("ix_component_edges_audit_id", "audit_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID]
    source_id: Mapped[UUID]
    target_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(16))
    observed: Mapped[str] = mapped_column(String(8), default="static")
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    evidence_id: Mapped[UUID]


class FindingRecord(Base):
    __tablename__ = "findings"
    __table_args__ = (
        _audit_fk("findings"),
        UniqueConstraint("audit_id", "fingerprint", name="uq_findings_audit_id_fingerprint"),
        # Lets other tables require that a finding belongs to a given audit.
        UniqueConstraint("id", "audit_id", name="uq_findings_id_audit_id"),
        CheckConstraint(
            "severity in ('critical','high','medium','low','informational')",
            name="severity_valid",
        ),
        CheckConstraint(
            "verification in ('verified','hypothesis','disputed','refuted')",
            name="verification_valid",
        ),
        CheckConstraint("confidence >= 0 and confidence <= 1", name="confidence_range"),
        Index("ix_findings_audit_id", "audit_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID]
    agent_run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"))
    agent: Mapped[str] = mapped_column(String(16))
    rule: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    impact: Mapped[str] = mapped_column(Text)
    recommendation: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(16))
    verification: Mapped[str] = mapped_column(String(16))
    confidence: Mapped[float] = mapped_column(Float)
    observation: Mapped[str] = mapped_column(String(8))
    # What the finding is about, in words: a file, a package, a host. Map findings also link
    # to a component.
    subject: Mapped[str | None] = mapped_column(String(300))
    component_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("components.id", ondelete="SET NULL")
    )


class FindingEvidence(Base):
    __tablename__ = "finding_evidence"
    __table_args__ = (
        CheckConstraint("relation in ('supports','contradicts')", name="relation_valid"),
    )

    finding_id: Mapped[UUID] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), primary_key=True
    )
    evidence_id: Mapped[UUID] = mapped_column(
        ForeignKey("evidence.id", ondelete="CASCADE"), primary_key=True
    )
    relation: Mapped[str] = mapped_column(String(16), default="supports")


class ModelCall(Base):
    """One request to a language model, charged to one audit or one builder project.
    Prompts are not stored; their hash is."""

    __tablename__ = "model_calls"
    __table_args__ = (
        _audit_fk("model_calls"),
        ForeignKeyConstraint(
            ["builder_project_id", "workspace_id"],
            ["builder_projects.id", "builder_projects.workspace_id"],
            ondelete="CASCADE",
            name="fk_model_calls_builder_project",
        ),
        CheckConstraint("status in ('ok','refused','invalid_output','error')", name="status_valid"),
        CheckConstraint("num_nonnulls(audit_id, builder_project_id) = 1", name="one_owner"),
        Index("ix_model_calls_audit_id", "audit_id"),
        Index("ix_model_calls_builder_project_id", "builder_project_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID | None]
    builder_project_id: Mapped[UUID | None]
    # Kept when a failed attempt is discarded, so retries still count against the budget.
    agent_run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL")
    )
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(64))
    prompt_sha256: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TestResultRecord(Base):
    """One journey's outcome in one audit. Passed and failed need evidence of execution."""

    __test__ = False
    __tablename__ = "test_results"
    __table_args__ = (
        _audit_fk("test_results"),
        ForeignKeyConstraint(
            ["evidence_id", "audit_id"],
            ["evidence.id", "evidence.audit_id"],
            ondelete="CASCADE",
            name="fk_test_results_evidence",
        ),
        CheckConstraint(
            "status in ('passed','failed','partially_passed','not_implemented','blocked',"
            "'not_tested')",
            name="status_valid",
        ),
        CheckConstraint(
            "status not in ('passed','failed','partially_passed') or evidence_id is not null",
            name="result_has_evidence",
        ),
        Index("ix_test_results_audit_id", "audit_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID]
    agent_run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"))
    journey_id: Mapped[UUID | None]  # no FK: the journey may be edited or deleted later
    requirement_id: Mapped[UUID | None]
    kind: Mapped[str] = mapped_column(String(16))  # journey or page_load
    name: Mapped[str] = mapped_column(String(200))
    host: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(24))
    actual: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    page_errors: Mapped[list[str]] = mapped_column(JSONB, default=list)
    blocked_hosts: Mapped[list[str]] = mapped_column(JSONB, default=list)
    evidence_id: Mapped[UUID | None]
    duration_ms: Mapped[int | None]


class PageMeasurementRecord(Base):
    """One page measured by the Product agent: timing, layout and accessibility rules."""

    __tablename__ = "page_measurements"
    __table_args__ = (
        _audit_fk("page_measurements"),
        ForeignKeyConstraint(
            ["evidence_id", "audit_id"],
            ["evidence.id", "evidence.audit_id"],
            ondelete="CASCADE",
            name="fk_page_measurements_evidence",
        ),
        CheckConstraint("status in ('measured','blocked')", name="status_valid"),
        CheckConstraint(
            "status <> 'measured' or evidence_id is not null", name="measurement_has_evidence"
        ),
        Index("ix_page_measurements_audit_id", "audit_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID]
    agent_run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"))
    url: Mapped[str] = mapped_column(String(2000))
    final_url: Mapped[str | None] = mapped_column(String(2000))
    host: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(Text)
    http_status: Mapped[int | None]
    desktop: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    mobile: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    violations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    blocked_hosts: Mapped[list[str]] = mapped_column(JSONB, default=list)
    evidence_id: Mapped[UUID | None]
    duration_ms: Mapped[int | None]


class FeatureAssessmentRecord(Base):
    """A judgement of one feature's value. Never applied: negative ones wait for a person."""

    __tablename__ = "feature_assessments"
    __table_args__ = (
        _audit_fk("feature_assessments"),
        ForeignKeyConstraint(
            ["evidence_id", "audit_id"],
            ["evidence.id", "evidence.audit_id"],
            ondelete="CASCADE",
            name="fk_feature_assessments_evidence",
        ),
        CheckConstraint(
            "classification in ('essential','valuable','optional','redundant','unnecessary',"
            "'harmful')",
            name="classification_valid",
        ),
        CheckConstraint("certainty >= 0 and certainty <= 1", name="certainty_range"),
        # Mirrors the contract: an uncertain negative judgement must ask the user.
        CheckConstraint(
            "classification not in ('redundant','unnecessary','harmful') or certainty >= 0.8 "
            "or needs_user_confirmation",
            name="uncertain_negative_asks",
        ),
        CheckConstraint(
            "decision is null or decision in ('keep','remove','unsure')", name="decision_valid"
        ),
        Index("ix_feature_assessments_audit_id", "audit_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID]
    agent_run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"))
    requirement_id: Mapped[UUID | None]
    feature: Mapped[str] = mapped_column(Text)
    classification: Mapped[str] = mapped_column(String(16))
    rationale: Mapped[str] = mapped_column(Text)
    certainty: Mapped[float]
    needs_user_confirmation: Mapped[bool]
    question: Mapped[str | None] = mapped_column(Text)
    evidence_id: Mapped[UUID]
    decision: Mapped[str | None] = mapped_column(String(16))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FindingReconciliation(Base):
    """What the Chief agent concluded about a finding after comparing it with other evidence."""

    __tablename__ = "finding_reconciliations"
    __table_args__ = (
        _audit_fk("finding_reconciliations"),
        CheckConstraint("relation in ('corroborates','contradicts')", name="relation_valid"),
        CheckConstraint(
            "outcome in ('verified','hypothesis','disputed','refuted')", name="outcome_valid"
        ),
        # Reconciliation may lower a finding's standing, never raise it.
        CheckConstraint(
            "array_position(ARRAY['refuted','disputed','hypothesis','verified'], outcome) <= "
            "array_position(ARRAY['refuted','disputed','hypothesis','verified'], previous)",
            name="never_raises",
        ),
        Index("ix_finding_reconciliations_audit_id", "audit_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    audit_id: Mapped[UUID]
    agent_run_id: Mapped[UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"))
    finding_id: Mapped[UUID] = mapped_column(ForeignKey("findings.id", ondelete="CASCADE"))
    related_finding_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE")
    )
    relation: Mapped[str] = mapped_column(String(16))
    previous: Mapped[str] = mapped_column(String(16))
    outcome: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(Text)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
