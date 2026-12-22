"""Workspaces: members, roles, invitations and usage."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Response
from pydantic import BaseModel, StringConstraints
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from vibe_audit.activity.service import record
from vibe_audit.ci.models import CiToken
from vibe_audit.core.errors import AppError, not_found
from vibe_audit.core.mail import Mail, deliver, one_line
from vibe_audit.identity.access import (
    WORKSPACE_COOKIE,
    Caller,
    CanManage,
    CanView,
    Config,
    CurrentSession,
    Db,
)
from vibe_audit.identity.account import Token
from vibe_audit.identity.models import Invitation, Membership, Role, User, Workspace
from vibe_audit.identity.security import digest, new_session_token
from vibe_audit.identity.service import Email, require_verified_email
from vibe_audit.usage import service as quotas

router = APIRouter(tags=["workspaces"])

INVITATION_LIFETIME = timedelta(days=7)
RANK = {Role.VIEWER: 0, Role.MEMBER: 1, Role.ADMIN: 2, Role.OWNER: 3}

RoleName = Literal["owner", "admin", "member", "viewer"]


class NameInput(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class InvitationInput(BaseModel):
    email: Email
    role: Literal["admin", "member", "viewer"]


class RoleInput(BaseModel):
    role: RoleName


class TokenInput(BaseModel):
    token: Token


class WorkspaceSummary(BaseModel):
    id: UUID
    name: str
    role: str
    current: bool


class MemberOut(BaseModel):
    user_id: UUID
    email: str
    display_name: str
    role: str
    joined_at: datetime


class InvitationOut(BaseModel):
    id: UUID
    email: str
    role: str
    expires_at: datetime
    # Only in the reply to creating it, and only when the server cannot send mail.
    link: str | None = None


class Limit(BaseModel):
    used: float
    limit: float


class WorkspaceOut(BaseModel):
    id: UUID
    name: str
    role: str
    members: list[MemberOut]
    invitations: list[InvitationOut]
    usage: dict[str, Limit]


class InvitationPreview(BaseModel):
    workspace_name: str
    email: str
    role: str


def _log(db: Session, caller: Caller, action: str, **detail) -> None:
    record(
        db,
        action,
        workspace_id=caller.workspace_id,
        actor_id=caller.user.id,
        actor_email=caller.user.email,
        ip=caller.ip,
        **detail,
    )


def _pending():
    return (
        Invitation.accepted_at.is_(None),
        Invitation.revoked_at.is_(None),
        Invitation.expires_at > func.now(),
    )


@router.get("/workspaces")
def my_workspaces(caller: CanView, db: Db) -> list[WorkspaceSummary]:
    rows = db.execute(
        select(Workspace, Membership.role)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(Membership.user_id == caller.user.id)
        .order_by(Membership.created_at, Workspace.id)
    )
    return [
        WorkspaceSummary(id=w.id, name=w.name, role=role, current=w.id == caller.workspace_id)
        for w, role in rows
    ]


@router.post("/workspaces/{workspace_id}/open", status_code=204)
def open_workspace(
    workspace_id: UUID, session: CurrentSession, response: Response, db: Db, settings: Config
) -> None:
    """Remember which workspace this browser shows. Membership is still checked on every request."""
    if not db.get(Membership, (workspace_id, session.user_id)):
        raise not_found("Workspace")
    _remember(response, settings, workspace_id)


def _remember(response: Response, settings, workspace_id: UUID) -> None:
    response.set_cookie(
        WORKSPACE_COOKIE,
        str(workspace_id),
        max_age=365 * 86_400,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )


@router.get("/workspace")
def current_workspace(caller: CanView, db: Db, settings: Config) -> WorkspaceOut:
    members = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == caller.workspace_id)
        .order_by(Membership.created_at, User.id)
    ).all()
    invitations = []
    if caller.can_manage:
        invitations = db.scalars(
            select(Invitation)
            .where(Invitation.workspace_id == caller.workspace_id, *_pending())
            .order_by(Invitation.created_at)
        ).all()
    used = quotas.usage(db, caller.workspace_id)
    return WorkspaceOut(
        id=caller.workspace_id,
        name=caller.workspace_name,
        role=caller.role,
        members=[
            MemberOut(
                user_id=u.id,
                email=u.email,
                display_name=u.display_name,
                role=m.role,
                joined_at=m.created_at,
            )
            for m, u in members
        ],
        invitations=[
            InvitationOut(id=i.id, email=i.email, role=i.role, expires_at=i.expires_at)
            for i in invitations
        ],
        usage={
            "applications": Limit(used=used.applications, limit=settings.quota_applications),
            "builder_projects": Limit(
                used=used.builder_projects, limit=settings.quota_builder_projects
            ),
            "audits_today": Limit(used=used.audits_today, limit=settings.quota_audits_per_day),
            "storage_bytes": Limit(used=used.storage_bytes, limit=settings.quota_storage_bytes),
            "members": Limit(used=len(members), limit=settings.quota_members),
            "model_usd_30_days": Limit(
                used=float(used.model_usd_30_days), limit=settings.quota_model_usd_30_days
            ),
        },
    )


@router.put("/workspace", status_code=204)
def rename_workspace(body: NameInput, caller: CanManage, db: Db) -> None:
    db.execute(update(Workspace).where(Workspace.id == caller.workspace_id).values(name=body.name))
    _log(db, caller, "workspace.renamed", name=body.name)
    db.commit()


# --- members --------------------------------------------------------------------------------------


def _member(db: Session, caller: Caller, user_id: UUID) -> Membership:
    """The workspace is locked first, so two owners cannot demote each other at the same time."""
    quotas.lock(db, caller.workspace_id)
    member = db.get(Membership, (caller.workspace_id, user_id), populate_existing=True)
    if member is None:
        raise not_found("Member")
    return member


def _check_rank(db: Session, caller: Caller, *roles: str) -> None:
    """Nobody acts on someone above them, or hands out a role above their own. The caller's role
    is read again under the lock: it may have just been lowered."""
    own = db.get(Membership, (caller.workspace_id, caller.user.id), populate_existing=True)
    if own is None or any(RANK[Role(r)] > RANK[Role(own.role)] for r in roles):
        raise AppError(403, "forbidden", "Your role does not allow this action.")


def _keep_an_owner(db: Session, member: Membership) -> None:
    owners = db.scalar(
        select(func.count())
        .select_from(Membership)
        .where(Membership.workspace_id == member.workspace_id, Membership.role == Role.OWNER)
    )
    if member.role == Role.OWNER and (owners or 0) <= 1:
        raise AppError(409, "last_owner", "A workspace needs an owner. Choose another first.")


@router.put("/workspace/members/{user_id}", status_code=204)
def change_role(user_id: UUID, body: RoleInput, caller: CanManage, db: Db) -> None:
    member = _member(db, caller, user_id)
    _check_rank(db, caller, member.role, body.role)
    if body.role != Role.OWNER:
        _keep_an_owner(db, member)
    before, member.role = member.role, body.role
    _log(db, caller, "member.role_changed", member=str(user_id), before=before, after=body.role)
    db.commit()


@router.delete("/workspace/members/{user_id}", status_code=204)
def remove_member(user_id: UUID, caller: CanView, db: Db) -> None:
    """Managers remove others; anyone may leave."""
    member = _member(db, caller, user_id)
    if user_id != caller.user.id:
        if not caller.can_manage:
            raise AppError(403, "forbidden", "Your role does not allow this action.")
        _check_rank(db, caller, member.role)
    _keep_an_owner(db, member)
    user = db.get(User, user_id)
    # They may still have a copy of tokens they made.
    db.execute(
        update(CiToken)
        .where(
            CiToken.workspace_id == caller.workspace_id,
            CiToken.created_by == user_id,
            CiToken.revoked_at.is_(None),
        )
        .values(revoked_at=func.now())
    )
    db.delete(member)
    db.flush()
    left = select(Membership.role).where(Membership.user_id == user_id).limit(1)
    if user and not db.scalar(left):
        # Everyone keeps a workspace of their own to sign in to.
        create_workspace(db, user)
    _log(db, caller, "member.removed", member=str(user_id), email=user.email if user else None)
    db.commit()


def create_workspace(db: Session, user: User) -> Workspace:
    workspace = Workspace(name=f"{user.display_name}'s workspace")
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role=Role.OWNER))
    return workspace


# --- invitations ----------------------------------------------------------------------------------


@router.post("/workspace/invitations", status_code=201)
def invite(
    body: InvitationInput,
    caller: CanManage,
    tasks: BackgroundTasks,
    db: Db,
    settings: Config,
    mailer: Mail,
) -> InvitationOut:
    require_verified_email(caller.user, settings)
    quotas.lock(db, caller.workspace_id)
    _check_rank(db, caller, body.role)
    already = db.scalar(
        select(User.id)
        .join(Membership, Membership.user_id == User.id)
        .where(User.email == body.email, Membership.workspace_id == caller.workspace_id)
    )
    if already:
        raise AppError(409, "already_member", "They are already a member.", "email")
    # A new invitation replaces an earlier one to the same address.
    db.execute(
        update(Invitation)
        .where(
            Invitation.workspace_id == caller.workspace_id,
            Invitation.email == body.email,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
        .values(revoked_at=func.now())
    )
    _check_places(db, settings, caller.workspace_id, adding=1)
    sent_today = db.scalar(
        select(func.count())
        .select_from(Invitation)
        .where(
            Invitation.workspace_id == caller.workspace_id,
            Invitation.created_at > datetime.now(UTC) - timedelta(days=1),
        )
    )
    if (sent_today or 0) >= settings.invitations_max_per_day:
        raise AppError(429, "too_many_invitations", "Too many invitations today. Try tomorrow.")

    token = new_session_token()
    invitation = Invitation(
        workspace_id=caller.workspace_id,
        email=body.email,
        role=body.role,
        token_hash=digest(token),
        invited_by=caller.user.id,
        emailed=mailer is not None,
        expires_at=datetime.now(UTC) + INVITATION_LIFETIME,
    )
    db.add(invitation)
    _log(db, caller, "member.invited", email=body.email, role=body.role)
    db.commit()
    link = f"{settings.web_url}/invitation#{token}"
    if mailer:
        inviter, name = one_line(caller.user.display_name), one_line(caller.workspace_name)
        tasks.add_task(
            deliver,
            mailer,
            settings,
            body.email,
            "You are invited to a workspace on Vibe Audit AI",
            f"{inviter} ({caller.user.email}) invites you to join '{name}' as {body.role}:",
            link,
            "The link works for 7 days, for this email address only. If you do not know them, "
            "ignore this message.",
        )
    return InvitationOut(
        id=invitation.id,
        email=body.email,
        role=body.role,
        expires_at=invitation.expires_at,
        link=None if mailer else link,
    )


def _check_places(db: Session, settings, workspace_id: UUID, adding: int) -> None:
    members = db.scalar(
        select(func.count()).select_from(Membership).where(Membership.workspace_id == workspace_id)
    )
    pending = db.scalar(
        select(func.count())
        .select_from(Invitation)
        .where(Invitation.workspace_id == workspace_id, *_pending())
    )
    if (members or 0) + (pending or 0) + adding > settings.quota_members:
        raise AppError(
            409,
            "quota_reached",
            f"This workspace has reached its limit of {settings.quota_members} members, counting "
            "open invitations.",
        )


@router.delete("/workspace/invitations/{invitation_id}", status_code=204)
def revoke_invitation(invitation_id: UUID, caller: CanManage, db: Db) -> None:
    invitation = db.scalar(
        select(Invitation)
        .where(
            Invitation.id == invitation_id,
            Invitation.workspace_id == caller.workspace_id,
            *_pending(),
        )
        .with_for_update()
    )
    if invitation is None:
        raise not_found("Invitation")
    invitation.revoked_at = datetime.now(UTC)
    _log(db, caller, "member.invitation_revoked", email=invitation.email)
    db.commit()


def _by_token(db: Session, token: str, lock: bool = False) -> Invitation:
    query = select(Invitation).where(Invitation.token_hash == digest(token), *_pending())
    invitation = db.scalar(query.with_for_update() if lock else query)
    if invitation is None:
        raise AppError(
            410, "invitation_closed", "This invitation has expired, was withdrawn or was used."
        )
    return invitation


@router.post("/invitations/preview")
def preview_invitation(body: TokenInput, db: Db) -> InvitationPreview:
    """What the holder of the link is invited to. No account is needed to see it."""
    invitation = _by_token(db, body.token)
    workspace = db.get(Workspace, invitation.workspace_id)
    return InvitationPreview(
        workspace_name=workspace.name if workspace else "",
        email=invitation.email,
        role=invitation.role,
    )


@router.post("/invitations/accept", status_code=204)
def accept_invitation(
    body: TokenInput, session: CurrentSession, response: Response, db: Db, settings: Config
) -> None:
    quotas.lock(db, _by_token(db, body.token).workspace_id)
    invitation, user = _by_token(db, body.token, lock=True), session.user
    if user.email != invitation.email:
        raise AppError(
            403, "wrong_account", f"This invitation is for {invitation.email}. Sign in as them."
        )
    if db.get(Membership, (invitation.workspace_id, user.id)):
        raise AppError(409, "already_member", "You are already a member.")
    invitation.accepted_at = datetime.now(UTC)
    if invitation.emailed:  # the link reached them by mail, which confirms the address
        user.email_verified_at = user.email_verified_at or invitation.accepted_at
    db.add(Membership(workspace_id=invitation.workspace_id, user_id=user.id, role=invitation.role))
    record(
        db,
        "member.joined",
        workspace_id=invitation.workspace_id,
        actor_id=user.id,
        actor_email=user.email,
        role=invitation.role,
    )
    db.commit()
    _remember(response, settings, invitation.workspace_id)
