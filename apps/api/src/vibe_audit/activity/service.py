from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from vibe_audit.activity.models import AuditEvent


def record(
    db: Session,
    action: str,
    *,
    workspace_id: UUID | None = None,
    actor_id: UUID | None = None,
    actor_email: str | None = None,
    subject: tuple[str, UUID] | None = None,
    ip: str | None = None,
    **detail: Any,
) -> None:
    """Add an event to the caller's transaction, so the log and the change commit together.

    Never pass secrets, file contents or full URLs: query strings can carry tokens.
    """
    db.add(
        AuditEvent(
            workspace_id=workspace_id,
            actor_id=actor_id,
            actor_email=actor_email,
            action=action,
            subject_type=subject[0] if subject else None,
            subject_id=subject[1] if subject else None,
            detail=detail,
            ip=ip,
        )
    )
