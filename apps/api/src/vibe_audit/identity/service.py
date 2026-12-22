"""Sign-in limits, sessions, emailed tokens and two-step codes, shared by the identity routes."""

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import Request, Response
from pydantic import AfterValidator, EmailStr
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from vibe_audit.activity.service import record
from vibe_audit.core.crypto import KeyRing, get_key_ring
from vibe_audit.core.errors import AppError
from vibe_audit.core.settings import Settings
from vibe_audit.identity import totp
from vibe_audit.identity.models import (
    AccountToken,
    LoginAttempt,
    Membership,
    RecoveryCode,
    User,
    UserSession,
)
from vibe_audit.identity.security import digest, new_session_token, verify_password

Email = Annotated[EmailStr, AfterValidator(str.lower)]


def attempts(db: Session, settings: Settings, *conditions, minutes: int | None = None) -> int:
    since = datetime.now(UTC) - timedelta(minutes=minutes or settings.login_window_minutes)
    query = select(func.count()).select_from(LoginAttempt)
    return db.scalar(query.where(LoginAttempt.at > since, *conditions)) or 0


def too_many() -> AppError:
    return AppError(429, "too_many_attempts", "Too many attempts. Wait 15 minutes and try again.")


def note_attempt(db: Session, kind: str, email: str, ip: str) -> None:
    db.add(LoginAttempt(kind=kind, email_hash=digest(email), ip=ip))


def check_login_limits(db: Session, settings: Settings, email: str, ip: str) -> None:
    failed = LoginAttempt.kind == "login_failed"
    same_email, same_ip = LoginAttempt.email_hash == digest(email), LoginAttempt.ip == ip
    if (
        attempts(db, settings, failed, same_email, same_ip) >= settings.login_max_per_email_and_ip
        or attempts(db, settings, failed, same_ip) >= settings.login_max_per_ip
        or attempts(db, settings, failed, same_email) >= settings.login_max_per_email
    ):
        raise too_many()


def home_workspace(db: Session, user_id: UUID) -> UUID | None:
    return db.scalar(
        select(Membership.workspace_id)
        .where(Membership.user_id == user_id)
        .order_by(Membership.created_at, Membership.workspace_id)
        .limit(1)
    )


def log_account(db: Session, action: str, user: User, ip: str | None, **detail) -> None:
    record(
        db,
        action,
        workspace_id=home_workspace(db, user.id),
        actor_id=user.id,
        actor_email=user.email,
        ip=ip,
        **detail,
    )


# --- sessions -------------------------------------------------------------------------------------


def start_session(
    db: Session, settings: Settings, request: Request, response: Response, user: User
) -> None:
    token = new_session_token()
    lifetime = timedelta(days=settings.session_days)
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=digest(token),
            expires_at=datetime.now(UTC) + lifetime,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent", "")[:300] or None,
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


def revoke_sessions(db: Session, user_id: UUID, keep: UUID | None = None) -> int:
    query = update(UserSession).where(
        UserSession.user_id == user_id, UserSession.revoked_at.is_(None)
    )
    if keep:
        query = query.where(UserSession.id != keep)
    return db.execute(query.values(revoked_at=func.now())).rowcount


def confirm_password(db: Session, settings: Settings, user: User, password: str, ip: str) -> None:
    """Asked again before a change to how the account is protected. Shares the sign-in limits, so a
    stolen session cannot be used to guess the password."""
    check_login_limits(db, settings, user.email, ip)
    if not verify_password(user.password_hash, password):
        note_attempt(db, "login_failed", user.email, ip)
        db.commit()
        raise AppError(403, "bad_password", "That is not your current password.", "password")


# --- emailed tokens -------------------------------------------------------------------------------


def issue_token(db: Session, user: User, purpose: str, lifetime: timedelta) -> str:
    """A new single-use token; earlier ones for the same purpose stop working."""
    db.execute(
        delete(AccountToken).where(AccountToken.user_id == user.id, AccountToken.purpose == purpose)
    )
    token = new_session_token()
    db.add(
        AccountToken(
            user_id=user.id,
            purpose=purpose,
            email=user.email,
            token_hash=digest(token),
            expires_at=datetime.now(UTC) + lifetime,
        )
    )
    return token


def use_token(db: Session, token: str, purpose: str) -> User:
    """Consume a token. The delete is what makes it single-use, even for two requests at once."""
    row = db.execute(
        delete(AccountToken)
        .where(
            AccountToken.token_hash == digest(token),
            AccountToken.purpose == purpose,
            AccountToken.expires_at > func.now(),
        )
        .returning(AccountToken.user_id, AccountToken.email)
    ).first()
    user = row and db.get(User, row.user_id, with_for_update=True)
    if not user or user.email != row.email:
        raise AppError(410, "link_expired", "This link has expired or was already used.")
    return user


# --- two-step sign-in -----------------------------------------------------------------------------


def key_ring() -> KeyRing:
    keys = get_key_ring()
    if keys is None:
        raise AppError(
            409, "mfa_unavailable", "Two-step sign-in needs an encryption key on the server."
        )
    return keys


def secret_of(user: User) -> bytes:
    return key_ring().decrypt(user.totp_secret or b"", f"totp:{user.id}")


def use_totp(db: Session, user: User, code: str) -> bool:
    """Accept a code once: the step it belongs to must be later than the last one used."""
    step = totp.matching_step(secret_of(user), totp.normalise(code))
    if step is None:
        return False
    used = db.execute(
        update(User)
        .where(User.id == user.id, or_(User.totp_last_step.is_(None), User.totp_last_step < step))
        .values(totp_last_step=step)
    )
    return used.rowcount == 1


def use_recovery_code(db: Session, user: User, code: str) -> bool:
    used = db.execute(
        delete(RecoveryCode).where(
            RecoveryCode.user_id == user.id, RecoveryCode.code_hash == digest(totp.normalise(code))
        )
    )
    return used.rowcount == 1


def check_second_step(db: Session, settings: Settings, user: User, code: str, ip: str) -> str:
    """Returns how it was passed. Wrong codes have a daily limit of their own: whoever gets here
    already knows the password, and six digits must not be guessable by trying from many places."""
    # One at a time per account, so parallel guesses cannot all pass the count together.
    db.execute(select(User.id).where(User.id == user.id).with_for_update())
    failed = (LoginAttempt.kind == "mfa_failed", LoginAttempt.email_hash == digest(user.email))
    if attempts(db, settings, *failed, minutes=24 * 60) >= settings.mfa_max_failures_per_day:
        raise AppError(429, "too_many_codes", "Too many wrong codes. Try again tomorrow.")
    if use_totp(db, user, code):
        return "code"
    if use_recovery_code(db, user, code):
        return "recovery_code"
    note_attempt(db, "mfa_failed", user.email, ip)
    db.commit()
    raise AppError(401, "bad_code", "That code is not right, or was already used.", "code")


def replace_recovery_codes(db: Session, user: User) -> list[str]:
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    codes = totp.new_recovery_codes()
    db.add_all(RecoveryCode(user_id=user.id, code_hash=digest(totp.normalise(c))) for c in codes)
    return codes


def require_verified_email(user: User, settings: Settings) -> None:
    if settings.verified_email_required and user.email_verified_at is None:
        raise AppError(
            403, "email_not_verified", "Confirm your email address first (Account page)."
        )
