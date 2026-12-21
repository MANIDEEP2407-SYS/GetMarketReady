"""Workspace quotas. Every check that adds something first locks the workspace, so two requests at
once cannot both take the last place."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from vibe_audit.applications.models import Application, Source
from vibe_audit.builder.models import BuilderCheckpoint, BuilderProject
from vibe_audit.ci.models import CiRun
from vibe_audit.core.errors import AppError
from vibe_audit.core.settings import Settings
from vibe_audit.identity.models import Workspace
from vibe_audit.usage.models import UsageDay

MODEL_WINDOW_DAYS = 30


@dataclass(frozen=True)
class Usage:
    applications: int
    builder_projects: int
    audits_today: int
    storage_bytes: int
    model_usd_30_days: Decimal


def today() -> date:
    return datetime.now(UTC).date()


def _count(db: Session, model, workspace_id: UUID) -> int:
    query = select(func.count()).select_from(model).where(model.workspace_id == workspace_id)
    return db.scalar(query) or 0


def storage_bytes(db: Session, workspace_id: UUID) -> int:
    return sum(
        int(
            db.scalar(
                select(func.coalesce(func.sum(model.size_bytes), 0)).where(
                    model.workspace_id == workspace_id
                )
            )
            or 0
        )
        for model in (Source, BuilderCheckpoint, CiRun)
    )


def audits_today(db: Session, workspace_id: UUID) -> int:
    row = db.get(UsageDay, (workspace_id, today()), populate_existing=True)
    return row.audits if row else 0


def model_usd(db: Session, workspace_id: UUID) -> Decimal:
    since = today() - timedelta(days=MODEL_WINDOW_DAYS - 1)
    total = db.scalar(
        select(func.sum(UsageDay.model_usd)).where(
            UsageDay.workspace_id == workspace_id, UsageDay.day >= since
        )
    )
    return Decimal(total or 0)


def usage(db: Session, workspace_id: UUID) -> Usage:
    return Usage(
        applications=_count(db, Application, workspace_id),
        builder_projects=_count(db, BuilderProject, workspace_id),
        audits_today=audits_today(db, workspace_id),
        storage_bytes=storage_bytes(db, workspace_id),
        model_usd_30_days=model_usd(db, workspace_id),
    )


def lock(db: Session, workspace_id: UUID) -> None:
    # "for no key update": rows that merely refer to the workspace can still be inserted.
    db.execute(
        select(Workspace.id).where(Workspace.id == workspace_id).with_for_update(key_share=True)
    )


def _over(what: str) -> AppError:
    return AppError(409, "quota_reached", f"This workspace has reached its limit of {what}.")


def take_application(db: Session, settings: Settings, workspace_id: UUID) -> None:
    lock(db, workspace_id)
    if _count(db, Application, workspace_id) >= settings.quota_applications:
        raise _over(f"{settings.quota_applications} applications")


def take_builder_project(db: Session, settings: Settings, workspace_id: UUID) -> None:
    lock(db, workspace_id)
    if _count(db, BuilderProject, workspace_id) >= settings.quota_builder_projects:
        raise _over(f"{settings.quota_builder_projects} builder projects")


def take_storage(db: Session, settings: Settings, workspace_id: UUID, size: int) -> None:
    lock(db, workspace_id)
    if storage_bytes(db, workspace_id) + size > settings.quota_storage_bytes:
        raise _over(f"{settings.quota_storage_bytes // 1048576} MB of uploaded files")


def _add(db: Session, workspace_id: UUID, **amounts) -> None:
    row = insert(UsageDay).values(
        workspace_id=workspace_id, day=today(), **({"audits": 0, "model_usd": 0} | amounts)
    )
    db.execute(
        row.on_conflict_do_update(
            index_elements=["workspace_id", "day"],
            set_={name: getattr(UsageDay, name) + row.excluded[name] for name in amounts},
        )
    )


def take_audit(db: Session, settings: Settings, workspace_id: UUID) -> None:
    lock(db, workspace_id)
    if audits_today(db, workspace_id) >= settings.quota_audits_per_day:
        raise _over(f"{settings.quota_audits_per_day} audits a day. It resets at midnight UTC")
    _add(db, workspace_id, audits=1)


def add_model_cost(db: Session, workspace_id: UUID, cost: Decimal) -> None:
    if cost:
        _add(db, workspace_id, model_usd=cost)
