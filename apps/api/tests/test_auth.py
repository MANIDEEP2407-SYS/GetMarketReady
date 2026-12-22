from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from conftest import PASSWORD
from vibe_audit.core.settings import Settings
from vibe_audit.identity.models import User, UserSession


def test_register_signs_in_and_creates_an_owned_workspace(user):
    me = user.get("/auth/me").json()
    assert me["email"] == user.email
    assert me["role"] == "owner"
    assert me["workspace_name"] == "Dev's workspace"


def test_password_and_token_are_stored_only_as_hashes(user, db):
    row = db.scalar(select(User).where(User.email == user.email))
    assert row.password_hash.startswith("$argon2id$")
    token = user.http.cookies["vibe_session"]
    stored = db.scalar(select(UserSession.token_hash).where(UserSession.user_id == row.id))
    assert token not in stored and len(stored) == 64


def test_session_cookie_is_http_only_and_same_site(client):
    c = client()
    body = {"email": c.email, "display_name": "Dev", "password": PASSWORD}
    header = c.post("/auth/register", json=body).headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=lax" in header


def test_production_uses_a_secure_host_cookie_and_https_origins():
    base = {"environment": "production", "database_url": "postgresql://x", "mail_driver": "none"}
    settings = Settings(**base, allowed_origins=["https://app.example.com"])
    assert settings.secure_cookies and settings.session_cookie.startswith("__Host-")
    with pytest.raises(ValueError, match="https"):
        Settings(**base, allowed_origins=["http://app.example.com"])


def test_email_is_unique_regardless_of_case(user, client):
    body = {"email": user.email.upper(), "display_name": "Other", "password": PASSWORD}
    response = client().post("/auth/register", json=body)
    assert response.status_code == 409
    assert "email" in response.json()["error"]["fields"]


def test_short_password_is_rejected_without_echoing_it(client):
    c = client()
    body = {"email": c.email, "display_name": "Dev", "password": "hunter2"}
    response = c.post("/auth/register", json=body)
    assert response.status_code == 422
    assert "password" in response.json()["error"]["fields"]
    assert "hunter2" not in response.text


def test_logout_revokes_the_session_on_the_server(user, client):
    c = client()
    credentials = {"email": user.email, "password": PASSWORD}
    assert c.post("/auth/login", json=credentials).status_code == 200
    stolen = c.http.cookies["vibe_session"]
    assert c.post("/auth/logout").status_code == 204

    thief = client()
    thief.http.cookies.set("vibe_session", stolen)
    assert thief.get("/auth/me").status_code == 401
    assert user.get("/auth/me").status_code == 200  # other sessions are unaffected


def test_expired_session_is_rejected(user, db):
    owner = select(User.id).where(User.email == user.email).scalar_subquery()
    past = datetime.now(UTC) - timedelta(seconds=1)
    db.execute(update(UserSession).where(UserSession.user_id == owner).values(expires_at=past))
    db.commit()
    assert user.get("/auth/me").status_code == 401


def test_wrong_password_and_unknown_email_look_the_same(user, client):
    c = client()
    wrong = c.post("/auth/login", json={"email": user.email, "password": "nope"})
    unknown = c.post("/auth/login", json={"email": c.email, "password": "nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_repeated_failures_are_throttled_even_with_the_right_password(user, client):
    attacker = client()
    for _ in range(8):
        bad = attacker.post("/auth/login", json={"email": user.email, "password": "nope"})
        assert bad.status_code == 401
    good = {"email": user.email, "password": PASSWORD}
    assert attacker.post("/auth/login", json=good).status_code == 429
    assert client().post("/auth/login", json=good).status_code == 200  # victim is not locked out


@pytest.mark.parametrize(
    "headers",
    [{"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}],
)
def test_cross_origin_writes_are_rejected(user, headers):
    if "Origin" not in headers:
        del user.http.headers["Origin"]
    response = user.post("/applications", json={"name": "x", "description": "x"}, headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "bad_origin"
    assert user.get("/applications").json() == []
