from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from vibe_audit.core.database import Base


class Environment(StrEnum):
    LOCAL = "local"
    STAGING = "staging"
    PRODUCTION = "production"


class RequirementKind(StrEnum):
    FEATURE = "feature"
    JOURNEY = "journey"
    EXTERNAL_SERVICE = "external_service"


class SourceKind(StrEnum):
    URL = "url"
    GITHUB = "github"
    ARCHIVE = "archive"
    DOCUMENT = "document"


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("id", "workspace_id", name="uq_applications_id_workspace_id"),
        CheckConstraint(
            "environment in ('local','staging','production')", name="environment_valid"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    target_audience: Mapped[str] = mapped_column(Text, default="")
    main_purpose: Mapped[str] = mapped_column(Text, default="")
    environment: Mapped[str] = mapped_column(String(16))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    requirements: Mapped[list["Requirement"]] = relationship(
        order_by="Requirement.position", cascade="all, delete-orphan", passive_deletes=True
    )
    sources: Mapped[list["Source"]] = relationship(
        order_by="Source.created_at", cascade="all, delete-orphan", passive_deletes=True
    )
    authorizations: Mapped[list["TestAuthorization"]] = relationship(
        order_by="TestAuthorization.granted_at.desc()",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    verifications: Mapped[list["HostVerification"]] = relationship(
        order_by="HostVerification.created_at",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    journeys: Mapped[list["Journey"]] = relationship(
        order_by="Journey.created_at", cascade="all, delete-orphan", passive_deletes=True
    )


class Requirement(Base):
    __tablename__ = "requirements"
    __table_args__ = (
        CheckConstraint("kind in ('feature','journey','external_service')", name="kind_valid"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(24))
    text: Mapped[str] = mapped_column(Text)
    position: Mapped[int]


def _tenant_fk(table: str) -> ForeignKeyConstraint:
    """A child row must sit in the same workspace as its application."""
    return ForeignKeyConstraint(
        ["application_id", "workspace_id"],
        ["applications.id", "applications.workspace_id"],
        ondelete="CASCADE",
        name=f"fk_{table}_application",
    )


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (
        _tenant_fk("sources"),
        CheckConstraint("kind in ('url','github','archive','document')", name="kind_valid"),
        Index("ix_sources_application_id", "application_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    application_id: Mapped[UUID]
    kind: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(String(255))
    locator: Mapped[str | None] = mapped_column(Text)
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    storage_key: Mapped[str | None] = mapped_column(String(255))
    sha256: Mapped[str | None] = mapped_column(String(64))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TestAuthorization(Base):
    __tablename__ = "test_authorizations"
    __test__ = False  # not a pytest class
    __table_args__ = (
        _tenant_fk("test_authorizations"),
        CheckConstraint("expires_at > granted_at", name="expiry_after_grant"),
        Index("ix_test_authorizations_application_id", "application_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    application_id: Mapped[UUID]
    target_host: Mapped[str] = mapped_column(String(255))
    statement_version: Mapped[str] = mapped_column(String(16))
    statement: Mapped[str] = mapped_column(Text)
    granted_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    granted_by_email: Mapped[str] = mapped_column(String(254))
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class HostVerification(Base):
    """Proof that the user controls a host: a token they publish at a fixed path on it.

    The token is checked again at the start of every audit that tests the host, so removing the
    file stops testing.
    """

    __tablename__ = "host_verifications"
    __table_args__ = (
        _tenant_fk("host_verifications"),
        UniqueConstraint("application_id", "host", name="uq_host_verifications_application_host"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    application_id: Mapped[UUID]
    host: Mapped[str] = mapped_column(String(255))
    token: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class Journey(Base):
    """A script that checks one user flow in a browser (see analysis/journeys.py).

    Journeys a person writes are approved when saved. Journeys a language model drafts start as
    drafts and never run until a person approves them.
    """

    __tablename__ = "journeys"
    __table_args__ = (
        _tenant_fk("journeys"),
        CheckConstraint("status in ('approved','draft')", name="status_valid"),
        CheckConstraint("origin in ('user','model')", name="origin_valid"),
        Index("ix_journeys_application_id", "application_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workspace_id: Mapped[UUID]
    application_id: Mapped[UUID]
    requirement_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("requirements.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(120))
    script: Mapped[str] = mapped_column(Text)
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    writes: Mapped[bool]
    status: Mapped[str] = mapped_column(String(16))
    origin: Mapped[str] = mapped_column(String(8))
    created_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
