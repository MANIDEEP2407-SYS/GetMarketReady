from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from vibe_audit.activity.models import AuditEvent
from vibe_audit.identity.access import CanView, Db

router = APIRouter(prefix="/activity", tags=["activity"])


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    action: str
    actor_email: str | None
    detail: dict[str, Any]
    at: datetime


class EventPage(BaseModel):
    items: list[EventOut]
    next_before: int | None


@router.get("")
def list_events(
    caller: CanView,
    db: Db,
    before: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> EventPage:
    query = select(AuditEvent).where(AuditEvent.workspace_id == caller.workspace_id)
    if before is not None:
        query = query.where(AuditEvent.id < before)
    rows = db.scalars(query.order_by(AuditEvent.id.desc()).limit(limit + 1)).all()
    page = rows[:limit]
    return EventPage(
        items=[EventOut.model_validate(r) for r in page],
        next_before=page[-1].id if len(rows) > limit else None,
    )
