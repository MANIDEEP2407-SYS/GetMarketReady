from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from vibe_audit.core.database import Base


class CiToken(Base):
    """Lets a build start audits of one application and read their verdicts. Nothing else."""

    __tablename__ = "ci_tokens"
    __table_args__ = (
        ForeignKeyConstraint(
            ["application_id", "workspace_id"],
            ["applications.id", "applications.workspace_id"],
            ondelete="CASCADE",
            name="fk_ci_tokens_application",
        ),
        Index("ix_ci_tokens_application_id", "application_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    application_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CiRun(Base):
    """What a build submitted for one audit, and which earlier audit it is compared with."""

    __tablename__ = "ci_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["audit_id", "workspace_id"],
            ["audits.id", "audits.workspace_id"],
            ondelete="CASCADE",
            name="fk_ci_runs_audit",
        ),
        CheckConstraint("size_bytes >= 0", name="size_not_negative"),
        CheckConstraint(
            "baseline_audit_id is null or base_branch is not null", name="baseline_needs_base"
        ),
        Index("ix_ci_runs_application_id_branch", "application_id", "branch"),
        Index("ix_ci_runs_workspace_id", "workspace_id"),
    )

    audit_id: Mapped[UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[UUID]
    application_id: Mapped[UUID]
    token_id: Mapped[UUID | None] = mapped_column(ForeignKey("ci_tokens.id", ondelete="SET NULL"))
    branch: Mapped[str] = mapped_column(String(255))
    commit_sha: Mapped[str] = mapped_column(String(64))
    # Null for a run that only records the state of its branch.
    base_branch: Mapped[str | None] = mapped_column(String(255))
    # Chosen when the run starts, so a later audit of the base branch does not move the target.
    baseline_audit_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("audits.id", ondelete="SET NULL")
    )
    # The submitted archive. Null once a later run has replaced it.
    storage_key: Mapped[str | None] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(default=0)
