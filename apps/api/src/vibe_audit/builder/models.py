"""Application Builder: projects and their checkpoints.

A checkpoint is an immutable archive of every generated file. Changes never edit a checkpoint:
they produce a new one whose parent is the one they started from, so any version can be
inspected, compared or restored, and nothing is lost.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from vibe_audit.core.database import Base

ACTIVE_STATES = ("planning", "generating", "changing")
STATES = ("planning", "plan_ready", "generating", "ready", "changing", "failed")


class BuilderProject(Base):
    __tablename__ = "builder_projects"
    __table_args__ = (
        UniqueConstraint("id", "workspace_id", name="uq_builder_projects_id_workspace_id"),
        CheckConstraint(f"state in {STATES}", name="state_valid"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    prompt: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16), default="planning")
    # The model's plan; code is generated only after a person approves it.
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    plan_approved_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    plan_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What the running or last step was asked to do; kept so a retried job repeats it.
    pending: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    budget_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    # The application this project's versions are audited as, created on the first audit, in
    # the same workspace (every lookup filters by workspace as well).
    application_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL")
    )
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class BuilderCheckpoint(Base):
    __tablename__ = "builder_checkpoints"
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "workspace_id"],
            ["builder_projects.id", "builder_projects.workspace_id"],
            ondelete="CASCADE",
            name="fk_builder_checkpoints_project",
        ),
        UniqueConstraint("project_id", "number", name="uq_builder_checkpoints_project_number"),
        CheckConstraint("kind in ('generated','change','restored')", name="kind_valid"),
        CheckConstraint("number >= 1", name="number_positive"),
        # Only the first checkpoint has no parent.
        CheckConstraint("(number = 1) = (parent_id is null)", name="parent_unless_first"),
        Index("ix_builder_checkpoints_project_id", "project_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    project_id: Mapped[UUID]
    number: Mapped[int]
    parent_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("builder_checkpoints.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(16))
    request: Mapped[str | None] = mapped_column(Text)  # the change a person asked for
    summary: Mapped[str] = mapped_column(Text)  # the model's description of what it did
    files: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)  # path, sha256, size
    storage_key: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
