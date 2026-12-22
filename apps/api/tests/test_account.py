"""Milestone 9: email confirmation, password reset, sessions and two-step sign-in."""

import re
import smtplib
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from conftest import PASSWORD
from vibe_audit.activity.models import AuditEvent
from vibe_audit.core.mail import SmtpMailer, deliver, get_mailer
from vibe_audit.core.settings import Settings, get_settings
from vibe_audit.identity import totp
from vibe_audit.identity.models import AccountToken, LoginAttempt, RecoveryCode, User

NEW = "a different long password"


def code_of(response):
    return response.json()["error"]["code"]


def link(message, page):
    [token] = re.findall(rf"http://localhost:3000/{page}#(\S+)", message.get_content())
    return token


def login(api, email, password=PASSWORD, code=None):
    return api.post("/auth/login", json={"email": email, "password": password, "code": code})


def user_row(db, email):
    db.expire_all()
    return db.scalar(select(User).where(User.email == email))


class Phone:
    """An authenticator app whose clock can be moved, so a test need not wait for the next code."""

    def __init__(self, monkeypatch):
        self.now, self.secret = time.time(), b""
        monkeypatch.setattr(totp.time, "time", lambda: self.now)

    def code(self, steps=1):
        self.now += steps * totp.STEP
        return totp.code_at(self.secret, int(self.now // totp.STEP))


@pytest.fixture
def phone(monkeypatch):
    return Phone(monkeypatch)


@pytest.fixture
def protected(user, phone):
    """An account with two-step sign-in on. Returns (user, phone, recovery codes)."""
    import base64

    setup = user.post("/auth/mfa/setup", json={"password": PASSWORD}).json()
    phone.secret = base64.b32decode(setup["secret"])
    done = user.post("/auth/mfa/enable", json={"code": phone.code()})
    assert done.status_code == 200, done.text
    return user, phone, done.json()["recovery_codes"]


# --- email ----------------------------------------------------------------------------------------


def test_registration_sends_a_link_that_confirms_the_address_once(user, client, mailbox, db):
    [message] = mailbox(user.email)
    token = link(message, "verify-email")
    assert not user.get("/auth/account").json()["email_verified"]
    assert db.scalar(select(func.count()).where(AccountToken.token_hash == token)) == 0  # hashed
    # Opened on another device, signed out.
    assert client().post("/auth/verify-email", json={"token": token}).status_code == 204
    assert user.get("/auth/account").json()["email_verified"]
    again = client().post("/auth/verify-email", json={"token": token})
    assert again.status_code == 410 and code_of(again) == "link_expired"
    assert code_of(user.post("/auth/verify-email/send")) == "already_verified"


def test_a_token_expires_and_works_only_for_its_purpose_and_address(user, client, mailbox, db):
    token = link(mailbox(user.email)[0], "verify-email")
    reset = client().post("/auth/password/reset", json={"token": token, "password": NEW})
    assert reset.status_code == 410

    row = select(AccountToken.id).where(AccountToken.email == user.email).scalar_subquery()
    change = update(AccountToken).where(AccountToken.id == row)
    db.execute(change.values(email="someone-else@example.com"))
    db.commit()
    assert client().post("/auth/verify-email", json={"token": token}).status_code == 410

    assert user.post("/auth/verify-email/send").status_code == 202
    second = link(mailbox(user.email)[1], "verify-email")
    past = datetime.now(UTC) - timedelta(seconds=1)
    db.execute(change.values(expires_at=past))
    db.commit()
    assert client().post("/auth/verify-email", json={"token": second}).status_code == 410
    assert not user.get("/auth/account").json()["email_verified"]


def test_a_new_link_replaces_the_old_one_and_mail_is_limited(user, client, mailbox):
    for _ in range(4):
        assert user.post("/auth/verify-email/send").status_code == 202
    assert user.post("/auth/verify-email/send").status_code == 429
    messages = mailbox(user.email)
    assert len(messages) == 5  # one at registration, four asked for
    old, latest = (link(m, "verify-email") for m in (messages[-2], messages[-1]))
    assert client().post("/auth/verify-email", json={"token": old}).status_code == 410
    assert client().post("/auth/verify-email", json={"token": latest}).status_code == 204


def test_an_unconfirmed_address_cannot_authorize_testing_where_that_is_required(
    app, user, mailbox, client
):
    settings = get_settings().model_copy(update={"require_verified_email": True})
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        app_id = user.create_app()["id"]
        user.post(f"/applications/{app_id}/sources/url", json={"url": "https://shop.example.com"})
        version = user.get("/applications/authorization-statement").json()["version"]
        grant = {"target_host": "shop.example.com", "statement_version": version, "accepted": True}
        assert user.get("/auth/me").json()["must_verify_email"]
        refused = user.post(f"/applications/{app_id}/authorizations", json=grant)
        assert refused.status_code == 403 and code_of(refused) == "email_not_verified"
        token = link(mailbox(user.email)[0], "verify-email")
        client().post("/auth/verify-email", json={"token": token})
        assert not user.get("/auth/me").json()["must_verify_email"]
        assert user.post(f"/applications/{app_id}/authorizations", json=grant).status_code == 201
    finally:
        del app.dependency_overrides[get_settings]


# --- password -------------------------------------------------------------------------------------


def test_forgotten_password(user, client, mailbox, db):
    c = client()
    known = c.post("/auth/password/forgot", json={"email": user.email})
    unknown = c.post("/auth/password/forgot", json={"email": c.email})
    assert known.status_code == unknown.status_code == 202 and known.text == unknown.text
    assert mailbox(c.email) == []
    token = link(mailbox(user.email)[-1], "reset-password")

    short = c.post("/auth/password/reset", json={"token": token, "password": "short"})
    assert short.status_code == 422  # and the link still works
    done = c.post("/auth/password/reset", json={"token": token, "password": NEW})
    assert done.status_code == 204 and "set-cookie" not in done.headers
    assert user.get("/auth/me").status_code == 401  # every session ended, the thief's too
    assert login(c, user.email).status_code == 401
    assert login(c, user.email, NEW).status_code == 200
    assert "was reset" in mailbox(user.email)[-1]["Subject"]
    assert user_row(db, user.email).email_verified_at
    assert c.post("/auth/password/reset", json={"token": token, "password": NEW}).status_code == 410


def test_changing_the_password_needs_the_current_one_and_ends_other_sessions(user, client):
    other = client()
    assert login(other, user.email).status_code == 200
    wrong = user.post("/auth/password/change", json={"password": "nope", "new_password": NEW})
    assert wrong.status_code == 403 and wrong.json()["error"]["fields"]["password"]
    assert other.get("/auth/me").status_code == 200
    right = {"password": PASSWORD, "new_password": NEW}
    assert user.post("/auth/password/change", json=right).status_code == 204
    assert user.get("/auth/me").status_code == 200 and other.get("/auth/me").status_code == 401
    assert login(client(), user.email, NEW).status_code == 200


def test_a_stolen_session_cannot_guess_the_password(user):
    for _ in range(8):
        user.post("/auth/password/change", json={"password": "nope", "new_password": NEW})
    right = {"password": PASSWORD, "new_password": NEW}
    assert user.post("/auth/password/change", json=right).status_code == 429


# --- sessions -------------------------------------------------------------------------------------


def test_sessions_are_listed_and_ended_only_by_their_owner(user, client):
    other, stranger = client(), client().register()
    other.http.headers["User-Agent"] = "Another browser"
    login(other, user.email)
    sessions = user.get("/auth/account").json()["sessions"]
    assert [s["current"] for s in sessions] == [False, True]
    assert sessions[0]["user_agent"] == "Another browser" and sessions[0]["ip"].startswith("10.")
    assert "token" not in str(sessions)

    target = sessions[0]["id"]
    assert stranger.delete(f"/auth/sessions/{target}").status_code == 404
    assert other.get("/auth/me").status_code == 200
    assert user.delete(f"/auth/sessions/{target}").status_code == 204
    assert other.get("/auth/me").status_code == 401

    login(other, user.email)
    assert user.post("/auth/sessions/end-others").status_code == 204
    assert other.get("/auth/me").status_code == 401 and user.get("/auth/me").status_code == 200
    assert stranger.get("/auth/me").status_code == 200


# --- two-step sign-in -----------------------------------------------------------------------------


def test_the_published_test_vectors():
    """RFC 6238, appendix B (SHA-1), last six digits."""
    secret = b"12345678901234567890"
    for at, code in [(59, "287082"), (1111111109, "081804"), (20000000000, "353130")]:
        assert totp.code_at(secret, at // 30) == code
        assert totp.matching_step(secret, code, now=at + 30) == at // 30  # a slow clock
        assert totp.matching_step(secret, code, now=at + 90) is None


def test_two_step_sign_in(protected, client, db):
    user, phone, _ = protected
    c = client()
    asked = login(c, user.email)
    assert asked.status_code == 401 and code_of(asked) == "code_required"
    assert "set-cookie" not in asked.headers
    # A wrong password never reveals that two-step sign-in is on.
    assert code_of(login(c, user.email, "nope")) == "bad_credentials"
    assert code_of(login(c, user.email, code="000000")) == "bad_code"
    code = phone.code()
    assert login(c, user.email, code=code).status_code == 200
    assert code_of(login(client(), user.email, code=code)) == "bad_code"  # seen over a shoulder

    row = user_row(db, user.email)
    assert phone.secret not in row.totp_secret
    account = user.get("/auth/account").json()
    assert account["mfa_enabled"] and account["recovery_codes_left"] == 10


def test_nothing_changes_until_the_setup_is_confirmed(user, client):
    assert user.post("/auth/mfa/setup", json={"password": "nope"}).status_code == 403
    assert code_of(user.post("/auth/mfa/enable", json={"code": "123456"})) == "mfa_not_pending"
    setup = user.post("/auth/mfa/setup", json={"password": PASSWORD}).json()
    assert setup["secret"] in setup["uri"] and setup["qr_svg"].lstrip().startswith("<")
    assert user.post("/auth/mfa/enable", json={"code": "000000"}).status_code == 401
    assert login(client(), user.email).status_code == 200
    assert not user.get("/auth/account").json()["mfa_enabled"]


def test_turning_it_on_ends_other_sessions(user, client, phone):
    import base64

    other = client()
    login(other, user.email)
    setup = user.post("/auth/mfa/setup", json={"password": PASSWORD}).json()
    phone.secret = base64.b32decode(setup["secret"])
    assert user.post("/auth/mfa/enable", json={"code": phone.code()}).status_code == 200
    assert other.get("/auth/me").status_code == 401 and user.get("/auth/me").status_code == 200
    again = user.post("/auth/mfa/setup", json={"password": PASSWORD})
    assert code_of(again) == "mfa_enabled"  # the secret cannot be swapped by a session alone


def test_recovery_codes_work_once_each(protected, client, db):
    user, phone, codes = protected
    assert len(set(codes)) == 10
    stored = db.scalars(
        select(RecoveryCode.code_hash).where(RecoveryCode.user_id == user_row(db, user.email).id)
    ).all()
    assert not {totp.normalise(c) for c in codes} & set(stored)
    assert login(client(), user.email, code=codes[0].upper()).status_code == 200
    assert login(client(), user.email, code=codes[0]).status_code == 401
    assert user.get("/auth/account").json()["recovery_codes_left"] == 9
    event = db.scalar(
        select(AuditEvent)
        .where(AuditEvent.actor_email == user.email, AuditEvent.action == "session.started")
        .order_by(AuditEvent.at.desc())
    )
    assert event.detail == {"second_step": "recovery_code"}

    body = {"password": PASSWORD, "code": phone.code()}
    fresh = user.post("/auth/mfa/recovery-codes", json=body).json()["recovery_codes"]
    assert login(client(), user.email, code=codes[1]).status_code == 401
    assert login(client(), user.email, code=fresh[0]).status_code == 200


def test_another_accounts_recovery_code_does_not_work(protected, client, db):
    user, _, codes = protected
    other = client().register()
    other_row = user_row(db, other.email)
    mine = db.scalars(select(RecoveryCode).where(RecoveryCode.user_id != other_row.id)).first()
    assert mine
    from vibe_audit.identity import service

    assert not service.use_recovery_code(db, other_row, codes[0])
    db.rollback()
    assert login(client(), user.email, code=codes[0]).status_code == 200


def test_wrong_codes_are_limited_per_account_from_every_address(protected, client, db):
    user, phone, codes = protected
    for _ in range(20):
        assert login(client(), user.email, code="000000").status_code == 401  # a new address each
    blocked = login(client(), user.email, code=phone.code())
    assert blocked.status_code == 429 and code_of(blocked) == "too_many_codes"
    assert login(client(), user.email, code=codes[0]).status_code == 429
    # The limit covers a day, not only the 15 minutes used for passwords.
    db.execute(
        update(LoginAttempt)
        .where(LoginAttempt.kind == "mfa_failed")
        .values(at=datetime.now(UTC) - timedelta(hours=12))
    )
    db.commit()
    assert login(client(), user.email, code=phone.code()).status_code == 429


def test_a_password_reset_does_not_remove_the_second_step(protected, client, mailbox):
    user, phone, _ = protected
    c = client()
    c.post("/auth/password/forgot", json={"email": user.email})
    token = link(mailbox(user.email)[-1], "reset-password")
    c.post("/auth/password/reset", json={"token": token, "password": NEW})
    assert code_of(login(c, user.email, NEW)) == "code_required"
    assert login(c, user.email, NEW, phone.code()).status_code == 200


def test_turning_it_off_needs_password_and_code(protected, client, db):
    user, phone, _ = protected
    for body in (
        {"password": "nope", "code": phone.code()},
        {"password": PASSWORD, "code": "0" * 6},
    ):
        assert user.post("/auth/mfa/disable", json=body).status_code in (401, 403)
    assert user.get("/auth/account").json()["mfa_enabled"]
    body = {"password": PASSWORD, "code": phone.code()}
    assert user.post("/auth/mfa/disable", json=body).status_code == 204
    assert login(client(), user.email).status_code == 200
    row = user_row(db, user.email)
    assert row.totp_secret is None and user.get("/auth/account").json()["recovery_codes_left"] == 0
    with pytest.raises(IntegrityError, match="mfa_needs_secret"):
        db.execute(update(User).where(User.id == row.id).values(totp_enabled_at=func.now()))
    db.rollback()


def test_account_routes_need_a_session(client):
    c = client()
    public = {"/auth/verify-email", "/auth/password/forgot", "/auth/password/reset"}
    public |= {"/auth/login", "/auth/register"}
    paths = c.http.app.openapi()["paths"]
    checked = 0
    for path, operations in paths.items():
        short = path.removeprefix("/api/v1")
        if not short.startswith("/auth/") or short in public:
            continue
        for method in operations:
            url = short.replace("{session_id}", str(uuid.uuid4()))
            assert getattr(c, method)(url).status_code == 401, (method, short)
            checked += 1
    assert checked >= 10


# --- mail -----------------------------------------------------------------------------------------


def test_a_mail_failure_does_not_fail_the_request_or_leak_the_link(app, client, caplog):
    class Broken:
        def send(self, message):
            raise smtplib.SMTPServerDisconnected(message.get_content())

    app.dependency_overrides[get_mailer] = lambda: Broken()
    try:
        client().register()
    finally:
        del app.dependency_overrides[get_mailer]
    assert "mail could not be sent: SMTPServerDisconnected" in caplog.text
    assert "verify-email#" not in caplog.text


def test_without_mail_the_features_that_need_it_say_so(app, user, client):
    app.dependency_overrides[get_mailer] = lambda: None
    try:
        assert not user.get("/auth/account").json()["mail_available"]
        assert code_of(user.post("/auth/verify-email/send")) == "no_mail"
        forgot = client().post("/auth/password/forgot", json={"email": user.email})
        assert code_of(forgot) == "no_mail"
        client().register()
    finally:
        del app.dependency_overrides[get_mailer]


def test_smtp_uses_tls_before_the_password(monkeypatch):
    calls = []

    class Smtp:
        def __init__(self, host, port, **options):
            calls.append((host, port))

        def __enter__(self):
            return self

        def __exit__(self, *_):
            calls.append("quit")

        def starttls(self, context):
            calls.append(("starttls", context.check_hostname))

        def login(self, name, password):
            calls.append(("login", name, password))

        def send_message(self, message):
            calls.append(message["Subject"])

    monkeypatch.setattr(smtplib, "SMTP", Smtp)
    settings = Settings(
        _env_file=None,
        database_url="x",
        mail_driver="smtp",
        smtp_host="mail.example.com",
        smtp_username="u",
        smtp_password="p",
    )
    deliver(SmtpMailer(settings), settings, "a@example.com", "Hi\r\nBcc: x@example.com", "Text")
    assert calls == [
        ("mail.example.com", 587),
        ("starttls", True),
        ("login", "u", "p"),
        "Hi Bcc: x@example.com",
        "quit",
    ]


@pytest.mark.parametrize(
    "bad",
    [
        {"mail_driver": "smtp"},
        {"mail_driver": "folder"},
        {"mail_driver": "smtp", "smtp_host": "h", "smtp_security": "none"},
        {"public_url": "http://app.example"},
    ],
)
def test_production_refuses_unsafe_mail_settings(bad):
    base = {"environment": "production", "database_url": "x"}
    base |= {"allowed_origins": ["https://a.example"], "encryption_keys": "a:x"}
    base |= {"mail_driver": "none"}
    Settings(_env_file=None, **base)
    with pytest.raises(ValueError):
        Settings(_env_file=None, **(base | bad))
