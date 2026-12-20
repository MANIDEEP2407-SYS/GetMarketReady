from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vibe_audit.activity.service import record
from vibe_audit.core.errors import AppError
from vibe_audit.core.settings import Settings
from vibe_audit.identity.access import (
    Caller,
    Config,
    CurrentSession,
    Db,
    client_ip,
    current_caller,
)
from vibe_audit.identity.models import LoginAttempt, Membership, Role, User, UserSession, Workspace
from vibe_audit.identity.security import digest, hash_password, new_session_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])

Email = Annotated[EmailStr, AfterValidator(str.lower)]


class Registration(BaseModel):
    email: Email
    display_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
    ]
    password: Annotated[str, Field(min_length=12, max_length=128)]


class Credentials(BaseModel):
    email: Email
    password: Annotated[str, Field(min_length=1, max_length=128)]


class Me(BaseModel):
    id: UUID
    email: str
    display_name: str
    workspace_id: UUID
    workspace_name: str
    role: str
    permissions: list[str]


def _count(db: Session, settings: Settings, *conditions) -> int:
    since = datetime.now(UTC) - timedelta(minutes=settings.login_window_minutes)
    query = select(func.count()).select_from(LoginAttempt)
    return db.scalar(query.where(LoginAttempt.at > since, *conditions)) or 0


def _too_many() -> AppError:
    return AppError(429, "too_many_attempts", "Too many attempts. Wait 15 minutes and try again.")


def _start_session(db: Session, settings: Settings, response: Response, user: User) -> None:
    token = new_session_token()
    lifetime = timedelta(days=settings.session_days)
    db.add(
        UserSession(
            user_id=user.id, token_hash=digest(token), expires_at=datetime.now(UTC) + lifetime
        )
    )
    response.set_cookie(
        settings.session_cookie,
        token,
        max_age=int(lifetime.total_seconds()),
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )


def _home_workspace(db: Session, user_id: UUID) -> UUID | None:
    return db.scalar(
        select(Membership.workspace_id)
        .where(Membership.user_id == user_id)
        .order_by(Membership.created_at, Membership.workspace_id)
        .limit(1)
    )


@router.post("/register", status_code=201)
def register(
    body: Registration, request: Request, response: Response, db: Db, settings: Config
) -> dict[str, UUID]:
    ip = client_ip(request)
    recent = _count(db, settings, LoginAttempt.kind == "register", LoginAttempt.ip == ip)
    if recent >= settings.registrations_max_per_ip:
        raise _too_many()
    # Committed separately, so that rejected registrations also count.
    db.add(LoginAttempt(kind="register", email_hash=digest(body.email), ip=ip))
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
    _start_session(db, settings, response, user)
    record(
        db,
        "account.registered",
        workspace_id=workspace.id,
        actor_id=user.id,
        actor_email=user.email,
        ip=ip,
    )
    db.commit()
    return {"id": user.id}


@router.post("/login")
def login(
    body: Credentials, request: Request, response: Response, db: Db, settings: Config
) -> dict[str, UUID]:
    ip, email_hash = client_ip(request), digest(body.email)
    failed = LoginAttempt.kind == "login_failed"
    same_email, same_ip = LoginAttempt.email_hash == email_hash, LoginAttempt.ip == ip
    if (
        _count(db, settings, failed, same_email, same_ip) >= settings.login_max_per_email_and_ip
        or _count(db, settings, failed, same_ip) >= settings.login_max_per_ip
        or _count(db, settings, failed, same_email) >= settings.login_max_per_email
    ):
        raise _too_many()

    user = db.scalar(select(User).where(User.email == body.email))
    if not verify_password(user.password_hash if user else None, body.password) or user is None:
        db.add(LoginAttempt(kind="login_failed", email_hash=email_hash, ip=ip))
        if user:
            record(
                db,
                "session.failed",
                workspace_id=_home_workspace(db, user.id),
                actor_email=user.email,
                ip=ip,
            )
        db.commit()
        raise AppError(401, "bad_credentials", "Email or password is incorrect.")

    _start_session(db, settings, response, user)
    record(
        db,
        "session.started",
        workspace_id=_home_workspace(db, user.id),
        actor_id=user.id,
        actor_email=user.email,
        ip=ip,
    )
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
def me(caller: Annotated[Caller, Depends(current_caller)]) -> Me:
    return Me(
        id=caller.user.id,
        email=caller.user.email,
        display_name=caller.user.display_name,
        workspace_id=caller.workspace_id,
        workspace_name=caller.workspace_name,
        role=caller.role,
        permissions=sorted(caller.permissions),
    )
