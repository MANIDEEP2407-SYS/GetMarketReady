"""Managing one's own account: email, password, sessions and two-step sign-in."""

import io
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

import segno
from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from vibe_audit.core.database import get_engine
from vibe_audit.core.errors import AppError, not_found
from vibe_audit.core.mail import Mail, Mailer, deliver
from vibe_audit.core.settings import Settings
from vibe_audit.identity import service, totp
from vibe_audit.identity.access import Config, CurrentSession, Db, client_ip
from vibe_audit.identity.models import LoginAttempt, RecoveryCode, User, UserSession
from vibe_audit.identity.security import digest, hash_password
from vibe_audit.identity.service import Email

router = APIRouter(prefix="/auth", tags=["account"])

VERIFY, RESET = "verify_email", "reset_password"
VERIFY_LIFETIME, RESET_LIFETIME = timedelta(hours=24), timedelta(hours=1)

Password = Annotated[str, Field(min_length=1, max_length=128)]
NewPassword = Annotated[str, Field(min_length=12, max_length=128)]
Token = Annotated[str, Field(min_length=20, max_length=100)]
Code = Annotated[str, Field(min_length=6, max_length=20)]


class TokenInput(BaseModel):
    token: Token


class ForgotInput(BaseModel):
    email: Email


class ResetInput(BaseModel):
    token: Token
    password: NewPassword


class ChangeInput(BaseModel):
    password: Password
    new_password: NewPassword


class PasswordInput(BaseModel):
    password: Password


class CodeInput(BaseModel):
    code: Code


class ProtectedInput(BaseModel):
    password: Password
    code: Code


class MfaSetup(BaseModel):
    secret: str
    uri: str
    qr_svg: str


class RecoveryCodes(BaseModel):
    recovery_codes: list[str]


class SessionOut(BaseModel):
    id: UUID
    created_at: datetime
    expires_at: datetime
    ip: str | None
    user_agent: str | None
    current: bool


class AccountOut(BaseModel):
    email: str
    email_verified: bool
    mail_available: bool
    mfa_available: bool
    mfa_enabled: bool
    recovery_codes_left: int
    sessions: list[SessionOut]


def _limit_mail(db: Session, settings: Settings, email: str, ip: str) -> None:
    mail = LoginAttempt.kind == "mail"
    if (
        service.attempts(db, settings, mail, LoginAttempt.ip == ip) >= settings.mail_max_per_ip
        or service.attempts(db, settings, mail, LoginAttempt.email_hash == digest(email))
        >= settings.mail_max_per_address
    ):
        raise service.too_many()
    service.note_attempt(db, "mail", email, ip)


def send_verification(mailer: Mailer, settings: Settings, email: str) -> None:
    """Runs after the response, with its own database session."""
    with Session(get_engine()) as db:
        user = db.scalar(select(User).where(User.email == email))
        if not user or user.email_verified_at:
            return
        token = service.issue_token(db, user, VERIFY, VERIFY_LIFETIME)
        db.commit()
    # The token is in the fragment: browsers do not send it to servers, so no log keeps it.
    deliver(
        mailer,
        settings,
        email,
        "Confirm your email address",
        "Confirm this address for your Vibe Audit AI account:",
        f"{settings.web_url}/verify-email#{token}",
        "The link works once, for 24 hours. If you did not create an account, ignore this message.",
    )


def _send_reset(mailer: Mailer, settings: Settings, email: str) -> None:
    with Session(get_engine()) as db:
        user = db.scalar(select(User).where(User.email == email))
        if not user:
            return
        token = service.issue_token(db, user, RESET, RESET_LIFETIME)
        db.commit()
    deliver(
        mailer,
        settings,
        email,
        "Reset your password",
        "Choose a new password for your Vibe Audit AI account:",
        f"{settings.web_url}/reset-password#{token}",
        "The link works once, for one hour. If you did not ask for this, ignore this message; your "
        "password has not changed.",
    )


def _notify(tasks: BackgroundTasks, mailer: Mail, settings: Settings, user: User, what: str):
    if mailer:
        tasks.add_task(
            deliver,
            mailer,
            settings,
            user.email,
            what,
            f"{what} on your Vibe Audit AI account.",
            f"If this was not you, reset your password now: {settings.web_url}/forgot-password",
        )


@router.get("/account")
def account(session: CurrentSession, db: Db, settings: Config, mailer: Mail) -> AccountOut:
    user = session.user
    rows = db.scalars(
        select(UserSession)
        .where(
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > func.now(),
        )
        .order_by(UserSession.created_at.desc())
        .limit(50)
    )
    left = select(func.count()).select_from(RecoveryCode).where(RecoveryCode.user_id == user.id)
    return AccountOut(
        email=user.email,
        email_verified=user.email_verified_at is not None,
        mail_available=mailer is not None,
        mfa_available=service.get_key_ring() is not None,
        mfa_enabled=user.totp_enabled_at is not None,
        recovery_codes_left=db.scalar(left) or 0,
        sessions=[
            SessionOut(
                id=s.id,
                created_at=s.created_at,
                expires_at=s.expires_at,
                ip=s.ip,
                user_agent=s.user_agent,
                current=s.id == session.id,
            )
            for s in rows
        ],
    )


# --- email ----------------------------------------------------------------------------------------


@router.post("/verify-email", status_code=204)
def verify_email(body: TokenInput, request: Request, db: Db) -> None:
    user = service.use_token(db, body.token, VERIFY)
    user.email_verified_at = user.email_verified_at or datetime.now(UTC)
    service.log_account(db, "account.email_verified", user, client_ip(request))
    db.commit()


@router.post("/verify-email/send", status_code=202)
def resend_verification(
    session: CurrentSession,
    request: Request,
    tasks: BackgroundTasks,
    db: Db,
    settings: Config,
    mailer: Mail,
) -> None:
    if mailer is None:
        raise AppError(409, "no_mail", "This server is not set up to send mail.")
    if session.user.email_verified_at:
        raise AppError(409, "already_verified", "Your email address is already confirmed.")
    _limit_mail(db, settings, session.user.email, client_ip(request))
    db.commit()
    tasks.add_task(send_verification, mailer, settings, session.user.email)


# --- password -------------------------------------------------------------------------------------


@router.post("/password/forgot", status_code=202)
def forgot_password(
    body: ForgotInput,
    request: Request,
    tasks: BackgroundTasks,
    db: Db,
    settings: Config,
    mailer: Mail,
) -> None:
    """The same answer, after the same work, whether or not the account exists."""
    if mailer is None:
        raise AppError(409, "no_mail", "This server is not set up to send mail.")
    _limit_mail(db, settings, body.email, client_ip(request))
    db.commit()
    tasks.add_task(_send_reset, mailer, settings, body.email)


@router.post("/password/reset", status_code=204)
def reset_password(
    body: ResetInput,
    request: Request,
    tasks: BackgroundTasks,
    db: Db,
    settings: Config,
    mailer: Mail,
) -> None:
    """Signs out every session. Two-step sign-in stays on: a mailbox alone must not remove it."""
    user = service.use_token(db, body.token, RESET)
    user.password_hash = hash_password(body.password)
    user.email_verified_at = user.email_verified_at or datetime.now(UTC)  # they read the mail
    service.revoke_sessions(db, user.id)
    service.log_account(db, "account.password_reset", user, client_ip(request))
    db.commit()
    _notify(tasks, mailer, settings, user, "Your password was reset")


@router.post("/password/change", status_code=204)
def change_password(
    body: ChangeInput,
    session: CurrentSession,
    request: Request,
    tasks: BackgroundTasks,
    db: Db,
    settings: Config,
    mailer: Mail,
) -> None:
    user, ip = session.user, client_ip(request)
    service.confirm_password(db, settings, user, body.password, ip)
    user.password_hash = hash_password(body.new_password)
    service.revoke_sessions(db, user.id, keep=session.id)
    service.log_account(db, "account.password_changed", user, ip)
    db.commit()
    _notify(tasks, mailer, settings, user, "Your password was changed")


# --- sessions -------------------------------------------------------------------------------------


@router.delete("/sessions/{session_id}", status_code=204)
def end_session(session_id: UUID, session: CurrentSession, db: Db) -> None:
    other = db.scalar(
        select(UserSession).where(
            UserSession.id == session_id, UserSession.user_id == session.user_id
        )
    )
    if other is None:
        raise not_found("Session")
    other.revoked_at = other.revoked_at or datetime.now(UTC)
    db.commit()


@router.post("/sessions/end-others", status_code=204)
def end_other_sessions(session: CurrentSession, request: Request, db: Db) -> None:
    ended = service.revoke_sessions(db, session.user_id, keep=session.id)
    service.log_account(db, "account.sessions_ended", session.user, client_ip(request), count=ended)
    db.commit()


# --- two-step sign-in -----------------------------------------------------------------------------


def _locked(db: Session, session: UserSession) -> User:
    return db.get(User, session.user_id, with_for_update=True, populate_existing=True)


@router.post("/mfa/setup")
def set_up_mfa(
    body: PasswordInput, session: CurrentSession, request: Request, db: Db, settings: Config
) -> MfaSetup:
    """Makes a secret. Nothing changes at sign-in until a code from it has been entered."""
    service.confirm_password(db, settings, session.user, body.password, client_ip(request))
    user = _locked(db, session)
    if user.totp_enabled_at:
        raise AppError(409, "mfa_enabled", "Two-step sign-in is already on.")
    secret = totp.new_secret()
    user.totp_secret = service.key_ring().encrypt(secret, f"totp:{user.id}")
    user.totp_last_step = None
    db.commit()
    link, picture = totp.uri(secret, user.email), io.BytesIO()
    segno.make(link, error="m").save(picture, kind="svg", scale=5, border=4, light="#ffffff")
    return MfaSetup(secret=totp.readable(secret), uri=link, qr_svg=picture.getvalue().decode())


@router.post("/mfa/enable")
def enable_mfa(
    body: CodeInput,
    session: CurrentSession,
    request: Request,
    tasks: BackgroundTasks,
    db: Db,
    settings: Config,
    mailer: Mail,
) -> RecoveryCodes:
    user, ip = _locked(db, session), client_ip(request)
    if user.totp_enabled_at or not user.totp_secret:
        raise AppError(409, "mfa_not_pending", "Start setting up two-step sign-in first.")
    service.check_second_step(db, settings, user, body.code, ip)
    user.totp_enabled_at = datetime.now(UTC)
    codes = service.replace_recovery_codes(db, user)
    service.revoke_sessions(db, user.id, keep=session.id)
    service.log_account(db, "account.mfa_enabled", user, ip)
    db.commit()
    _notify(tasks, mailer, settings, user, "Two-step sign-in was turned on")
    return RecoveryCodes(recovery_codes=codes)


def _confirm_both(body: ProtectedInput, session, request: Request, db: Session, settings) -> User:
    ip = client_ip(request)
    service.confirm_password(db, settings, session.user, body.password, ip)
    user = _locked(db, session)
    if not user.totp_enabled_at:
        raise AppError(409, "mfa_off", "Two-step sign-in is off.")
    service.check_second_step(db, settings, user, body.code, ip)
    return user


@router.post("/mfa/recovery-codes")
def new_recovery_codes(
    body: ProtectedInput, session: CurrentSession, request: Request, db: Db, settings: Config
) -> RecoveryCodes:
    user = _confirm_both(body, session, request, db, settings)
    codes = service.replace_recovery_codes(db, user)
    service.log_account(db, "account.recovery_codes_replaced", user, client_ip(request))
    db.commit()
    return RecoveryCodes(recovery_codes=codes)


@router.post("/mfa/disable", status_code=204)
def disable_mfa(
    body: ProtectedInput,
    session: CurrentSession,
    request: Request,
    tasks: BackgroundTasks,
    db: Db,
    settings: Config,
    mailer: Mail,
) -> None:
    user = _confirm_both(body, session, request, db, settings)
    user.totp_secret = user.totp_enabled_at = user.totp_last_step = None
    db.query(RecoveryCode).filter(RecoveryCode.user_id == user.id).delete()
    service.log_account(db, "account.mfa_disabled", user, client_ip(request))
    db.commit()
    _notify(tasks, mailer, settings, user, "Two-step sign-in was turned off")
