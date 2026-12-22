"""Improvement cycles: chosen findings, an approved fix, a re-audit and an outcome for each.

A cycle starts from a completed audit (the baseline) and the findings a person chose to fix. The
fix is made by the Application Builder for apps it made, after the person approves the request,
or by the person for any other app. A follow-up audit then decides each finding's outcome from
evidence. Outcomes are written once, by the worker, when the follow-up audit completes.
"""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from vibe_audit.core.database import Base

STATES = ("open", "complete", "cancelled")
OUTCOMES = ("resolved", "not_resolved", "regressed", "not_checked")


class ImprovementCycle(Base):
    __tablename__ = "improvement_cycles"
    __table_args__ = (
        ForeignKeyConstraint(
            ["application_id", "workspace_id"],
            ["applications.id", "applications.workspace_id"],
            ondelete="CASCADE",
            name="fk_improvement_cycles_application",
        ),
        ForeignKeyConstraint(
            ["baseline_audit_id", "workspace_id"],
            ["audits.id", "audits.workspace_id"],
            ondelete="CASCADE",
            name="fk_improvement_cycles_baseline",
        ),
        ForeignKeyConstraint(
            ["followup_audit_id", "workspace_id"],
            ["audits.id", "audits.workspace_id"],
            ondelete="CASCADE",
            name="fk_improvement_cycles_followup",
        ),
        UniqueConstraint("id", "workspace_id", name="uq_improvement_cycles_id_workspace_id"),
        UniqueConstraint(
            "id", "baseline_audit_id", name="uq_improvement_cycles_id_baseline_audit_id"
        ),
        UniqueConstraint("application_id", "number", name="uq_improvement_cycles_number"),
        CheckConstraint(f"state in {STATES}", name="state_valid"),
        CheckConstraint("number >= 1", name="number_positive"),
        CheckConstraint("followup_audit_id <> baseline_audit_id", name="followup_differs"),
        CheckConstraint(
            "(state = 'complete') = (completed_at is not null)", name="completed_when_complete"
        ),
        # One open cycle per application: a person finishes or cancels it before the next.
        Index(
            "uq_improvement_cycles_one_open",
            "application_id",
            unique=True,
            postgresql_where=text("state = 'open'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    application_id: Mapped[UUID]
    number: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(16), default="open")
    baseline_audit_id: Mapped[UUID]
    followup_audit_id: Mapped[UUID | None]
    # Set when the Application Builder makes the fix. Lookups also filter by workspace.
    builder_project_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("builder_projects.id", ondelete="SET NULL")
    )
    fix_request: Mapped[str | None] = mapped_column(Text)
    fix_from_version: Mapped[int | None] = mapped_column(Integer)
    fix_requested_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    fix_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Findings of the follow-up audit that the baseline did not have, where both looked, and
    # findings resolved by an earlier cycle that came back.
    changes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CycleFinding(Base):
    """A finding chosen in a cycle, and once decided, what the follow-up audit showed."""

    __tablename__ = "improvement_findings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cycle_id", "workspace_id"],
            ["improvement_cycles.id", "improvement_cycles.workspace_id"],
            ondelete="CASCADE",
            name="fk_improvement_findings_cycle",
        ),
        # A chosen finding belongs to the cycle's baseline audit.
        ForeignKeyConstraint(
            ["cycle_id", "baseline_audit_id"],
            ["improvement_cycles.id", "improvement_cycles.baseline_audit_id"],
            ondelete="CASCADE",
            name="fk_improvement_findings_baseline",
        ),
        ForeignKeyConstraint(
            ["finding_id", "baseline_audit_id"],
            ["findings.id", "findings.audit_id"],
            ondelete="CASCADE",
            name="fk_improvement_findings_finding",
        ),
        CheckConstraint(f"outcome in {OUTCOMES}", name="outcome_valid"),
        CheckConstraint("(outcome is null) = (decided_at is null)", name="decided_with_outcome"),
        # Every decision says what it rests on.
        CheckConstraint("outcome is null or note is not null", name="outcome_explained"),
    )

    cycle_id: Mapped[UUID] = mapped_column(primary_key=True)
    finding_id: Mapped[UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[UUID]
    baseline_audit_id: Mapped[UUID]
    outcome: Mapped[str | None] = mapped_column(String(16))
    note: Mapped[str | None] = mapped_column(Text)
    followup_finding_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    evidence_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # The checks compared: what the baseline's agent performed and whether the follow-up did too.
    basis: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
