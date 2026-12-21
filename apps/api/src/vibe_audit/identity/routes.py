from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from vibe_audit.activity.service import record
from vibe_audit.core.errors import AppError
from vibe_audit.core.mail import Mail
from vibe_audit.identity import service
from vibe_audit.identity.access import (
    Caller,
    Config,
    CurrentSession,
    Db,
    client_ip,
    current_caller,
)
from vibe_audit.identity.account import send_verification
from vibe_audit.identity.models import LoginAttempt, Membership, Role, User, Workspace
from vibe_audit.identity.security import hash_password, verify_password
from vibe_audit.identity.service import Email

router = APIRouter(prefix="/auth", tags=["auth"])


class Registration(BaseModel):
    email: Email
    display_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
    ]
    password: Annotated[str, Field(min_length=12, max_length=128)]


class Credentials(BaseModel):
    email: Email
    password: Annotated[str, Field(min_length=1, max_length=128)]
    code: Annotated[str, Field(max_length=20)] | None = None


class Me(BaseModel):
    id: UUID
    email: str
    display_name: str
    workspace_id: UUID
    workspace_name: str
    role: str
    permissions: list[str]
    must_verify_email: bool


@router.post("/register", status_code=201)
def register(
    body: Registration,
    request: Request,
    response: Response,
    tasks: BackgroundTasks,
    db: Db,
    settings: Config,
    mailer: Mail,
) -> dict[str, UUID]:
    ip = client_ip(request)
    recent = service.attempts(db, settings, LoginAttempt.kind == "register", LoginAttempt.ip == ip)
    if recent >= settings.registrations_max_per_ip:
        raise service.too_many()
    # Committed separately, so that rejected registrations also count.
    service.note_attempt(db, "register", body.email, ip)
    db.commit()

    user = User(
        email=body.email,
        display_name=body.display_name,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AppError(
            409, "email_taken", "An account with this email already exists.", "email"
        ) from None

    workspace = Workspace(name=f"{body.display_name}'s workspace")
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role=Role.OWNER))
    service.start_session(db, settings, request, response, user)
    record(
        db,
        "account.registered",
        workspace_id=workspace.id,
        actor_id=user.id,
        actor_email=user.email,
        ip=ip,
    )
    db.commit()
    if mailer:
        tasks.add_task(send_verification, mailer, settings, user.email)
    return {"id": user.id}


@router.post("/login")
def login(
    body: Credentials, request: Request, response: Response, db: Db, settings: Config
) -> dict[str, UUID]:
    """Password first, then, if two-step sign-in is on, a code sent with the same credentials. No
    half-signed-in state is kept between the two."""
    ip = client_ip(request)
    service.check_login_limits(db, settings, body.email, ip)
    user = db.scalar(select(User).where(User.email == body.email))
    if not verify_password(user.password_hash if user else None, body.password) or user is None:
        service.note_attempt(db, "login_failed", body.email, ip)
        if user:
            record(
                db,
                "session.failed",
                workspace_id=service.home_workspace(db, user.id),
                actor_email=user.email,
                ip=ip,
            )
        db.commit()
        raise AppError(401, "bad_credentials", "Email or password is incorrect.")

    method = {}
    if user.totp_enabled_at:
        if not body.code:
            raise AppError(401, "code_required", "Enter the code from your authenticator app.")
        method = {"second_step": service.check_second_step(db, settings, user, body.code, ip)}
    service.start_session(db, settings, request, response, user)
    service.log_account(db, "session.started", user, ip, **method)
    db.commit()
    return {"id": user.id}


@router.post("/logout", status_code=204)
def logout(response: Response, session: CurrentSession, db: Db, settings: Config) -> None:
    session.revoked_at = datetime.now(UTC)
    db.commit()
    response.delete_cookie(
        settings.session_cookie,
        path="/",
        secure=settings.secure_cookies,
        httponly=True,
        samesite="lax",
    )


@router.get("/me")
def me(caller: Annotated[Caller, Depends(current_caller)], settings: Config) -> Me:
    return Me(
        id=caller.user.id,
        email=caller.user.email,
        display_name=caller.user.display_name,
        workspace_id=caller.workspace_id,
        workspace_name=caller.workspace_name,
        role=caller.role,
        permissions=sorted(caller.permissions),
        must_verify_email=settings.verified_email_required
        and caller.user.email_verified_at is None,
    )
