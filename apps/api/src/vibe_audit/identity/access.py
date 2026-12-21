"""Who is calling, in which workspace, and what they may do."""

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from vibe_audit.core.database import get_db
from vibe_audit.core.errors import AppError, not_found
from vibe_audit.core.settings import Settings, get_settings
from vibe_audit.identity.models import Membership, Role, User, UserSession
from vibe_audit.identity.security import digest

WORKSPACE_COOKIE = "vibe_workspace"

# "function": released before the response is sent, so neither a slow visitor nor mail sent after
# the response keeps a connection from others.
Db = Annotated[Session, Depends(get_db, scope="function")]
Config = Annotated[Settings, Depends(get_settings)]


class Permission(StrEnum):
    VIEW = "view"
    EDIT = "edit"
    AUTHORIZE_TESTING = "authorize_testing"
    DELETE = "delete"
    MANAGE_MEMBERS = "manage_members"


_VIEWER = {Permission.VIEW}
_MEMBER = _VIEWER | {Permission.EDIT}
_ADMIN = _MEMBER | {
    Permission.AUTHORIZE_TESTING,
    Permission.DELETE,
    Permission.MANAGE_MEMBERS,
}

PERMISSIONS: dict[str, set[Permission]] = {
    Role.VIEWER: _VIEWER,
    Role.MEMBER: _MEMBER,
    Role.ADMIN: _ADMIN,
    Role.OWNER: _ADMIN,
}


def client_ip(request: Request) -> str:
    # Uvicorn resolves X-Forwarded-For only from proxies listed in --forwarded-allow-ips.
    return request.client.host if request.client else "unknown"


def current_session(request: Request, db: Db, settings: Config) -> UserSession:
    token = request.cookies.get(settings.session_cookie)
    session = token and db.scalar(
        select(UserSession)
        .options(joinedload(UserSession.user))
        .where(
            UserSession.token_hash == digest(token),
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > datetime.now(UTC),
        )
    )
    if not session:
        raise AppError(401, "signed_out", "Sign in to continue.")
    return session


CurrentSession = Annotated[UserSession, Depends(current_session)]


@dataclass(frozen=True)
class Caller:
    user: User
    workspace_id: UUID
    workspace_name: str
    role: str
    ip: str

    @property
    def permissions(self) -> set[Permission]:
        return PERMISSIONS[self.role]

    @property
    def can_manage(self) -> bool:
        return Permission.MANAGE_MEMBERS in self.permissions

    def require(self, permission: Permission) -> None:
        if permission not in self.permissions:
            raise AppError(403, "forbidden", "Your role does not allow this action.")


def _chosen_workspace(request: Request) -> UUID | None:
    try:
        return UUID(request.cookies.get(WORKSPACE_COOKIE, ""))
    except ValueError:
        return None


def current_caller(
    request: Request,
    session: CurrentSession,
    db: Db,
    x_workspace_id: Annotated[UUID | None, Header()] = None,
) -> Caller:
    query = (
        select(Membership)
        .options(joinedload(Membership.workspace))
        .where(Membership.user_id == session.user_id)
        .order_by(Membership.created_at, Membership.workspace_id)
        .limit(1)
    )
    membership = None
    if x_workspace_id:
        membership = db.scalar(query.where(Membership.workspace_id == x_workspace_id))
    else:
        # The cookie is only a preference: a workspace the user has left falls back to their first.
        if chosen := _chosen_workspace(request):
            membership = db.scalar(query.where(Membership.workspace_id == chosen))
        membership = membership or db.scalar(query)
    if not membership:
        raise not_found("Workspace")
    return Caller(
        user=session.user,
        workspace_id=membership.workspace_id,
        workspace_name=membership.workspace.name,
        role=membership.role,
        ip=client_ip(request),
    )


def allow(permission: Permission):
    """Route dependency: the caller, provided their role grants the permission."""

    def dependency(caller: Annotated[Caller, Depends(current_caller)]) -> Caller:
        caller.require(permission)
        return caller

    return Depends(dependency)


CanView = Annotated[Caller, allow(Permission.VIEW)]
CanEdit = Annotated[Caller, allow(Permission.EDIT)]
CanAuthorize = Annotated[Caller, allow(Permission.AUTHORIZE_TESTING)]
CanDelete = Annotated[Caller, allow(Permission.DELETE)]
CanManage = Annotated[Caller, allow(Permission.MANAGE_MEMBERS)]
