"""Milestone 9: members, roles, invitations, the workspace switcher and quotas."""

import re
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, text, update

from builder_fixtures import PROMPT, BuilderProvider
from conftest import FakeProvider, make_zip
from vibe_audit.audits.models import Audit
from vibe_audit.core.database import get_engine
from vibe_audit.core.mail import get_mailer
from vibe_audit.core.settings import get_settings
from vibe_audit.identity.models import Invitation, Membership, User
from vibe_audit.usage import service as quotas
from vibe_audit.usage.models import UsageDay


def code_of(response):
    return response.json()["error"]["code"]


def me(api):
    return api.get("/auth/me").json()


def user_id(db, api):
    return db.scalar(select(User.id).where(User.email == api.email))


@pytest.fixture
def settings(app):
    """Change settings for the API only."""

    def change(**values):
        changed = get_settings().model_copy(update=values)
        app.dependency_overrides[get_settings] = lambda: changed

    yield change
    app.dependency_overrides.pop(get_settings, None)


def invite(owner, mailbox, email, role="member"):
    response = owner.post("/workspace/invitations", json={"email": email, "role": role})
    assert response.status_code == 201, response.text
    assert response.json()["link"] is None  # it went by mail, so the reply does not carry it
    [token] = re.findall(r"/invitation#(\S+)", mailbox(email)[-1].get_content())
    return token


@pytest.fixture
def join(client, mailbox):
    """A new account that accepts an invitation. Its browser then shows the shared workspace."""

    def run(owner, role="member"):
        guest = client().register()
        token = invite(owner, mailbox, guest.email, role)
        accepted = guest.post("/invitations/accept", json={"token": token})
        assert accepted.status_code == 204, accepted.text
        return guest

    return run


# --- invitations ----------------------------------------------------------------------------------


def test_an_invitation_gives_the_role_it_names_and_works_once(user, client, mailbox, db):
    guest = client().register()
    app_id = user.create_app()["id"]
    assert guest.get(f"/applications/{app_id}").status_code == 404
    token = invite(user, mailbox, guest.email, "viewer")
    assert not db.scalar(select(Invitation.id).where(Invitation.token_hash == token))

    preview = client().post("/invitations/preview", json={"token": token}).json()
    assert preview == {
        "workspace_name": "Dev's workspace",
        "email": guest.email,
        "role": "viewer",
    }
    own = me(guest)["workspace_id"]
    assert guest.post("/invitations/accept", json={"token": token}).status_code == 204
    assert me(guest)["workspace_id"] == me(user)["workspace_id"] != own
    assert me(guest)["role"] == "viewer"
    assert guest.get("/auth/account").json()["email_verified"]
    assert guest.get(f"/applications/{app_id}").status_code == 200
    assert guest.post(f"/applications/{app_id}/audits").status_code == 403
    assert code_of(guest.post("/invitations/accept", json={"token": token})) == "invitation_closed"


def test_an_invitation_is_for_one_address(user, client, mailbox, db):
    token = invite(user, mailbox, "invited@example.com")
    stranger = client().register()
    refused = stranger.post("/invitations/accept", json={"token": token})
    assert refused.status_code == 403 and code_of(refused) == "wrong_account"
    assert client().post("/invitations/accept", json={"token": token}).status_code == 401
    assert stranger.get("/workspaces").json()[0]["id"] == me(stranger)["workspace_id"]
    assert len(stranger.get("/workspaces").json()) == 1


def test_expired_replaced_and_withdrawn_invitations_do_not_work(user, client, mailbox, db):
    guest = client().register()
    first = invite(user, mailbox, guest.email)
    second = invite(user, mailbox, guest.email, "viewer")  # replaces the first
    assert guest.post("/invitations/accept", json={"token": first}).status_code == 410
    [pending] = user.get("/workspace").json()["invitations"]
    assert pending["role"] == "viewer"

    stranger = client().register()
    assert stranger.delete(f"/workspace/invitations/{pending['id']}").status_code == 404
    assert user.delete(f"/workspace/invitations/{pending['id']}").status_code == 204
    assert guest.post("/invitations/accept", json={"token": second}).status_code == 410

    third = invite(user, mailbox, guest.email)
    past = datetime.now(UTC) - timedelta(seconds=1)
    db.execute(update(Invitation).where(Invitation.email == guest.email).values(expires_at=past))
    db.commit()
    assert guest.post("/invitations/accept", json={"token": third}).status_code == 410
    assert client().post("/invitations/preview", json={"token": third}).status_code == 410
    assert user.get("/workspace").json()["invitations"] == []


def test_without_mail_the_inviter_gets_the_link_and_it_confirms_nothing(app, user, client):
    guest = client().register()
    app.dependency_overrides[get_mailer] = lambda: None
    try:
        body = {"email": guest.email, "role": "member"}
        link = user.post("/workspace/invitations", json=body).json()["link"]
    finally:
        del app.dependency_overrides[get_mailer]
    token = link.split("#")[1]
    assert link.startswith("http://localhost:3000/invitation#")
    assert token not in user.get("/workspace").text
    assert guest.post("/invitations/accept", json={"token": token}).status_code == 204
    # The inviter saw the link, so using it does not show who reads the mailbox.
    assert not guest.get("/auth/account").json()["email_verified"]


def test_invitations_need_a_confirmed_address_where_that_is_required(user, settings):
    settings(require_verified_email=True)
    body = {"email": "x@example.com", "role": "member"}
    assert code_of(user.post("/workspace/invitations", json=body)) == "email_not_verified"


def test_invitation_input(user, join):
    for role in ("owner", "root"):
        body = {"email": "x@example.com", "role": role}
        assert user.post("/workspace/invitations", json=body).status_code == 422
    member = join(user)
    again = user.post("/workspace/invitations", json={"email": member.email, "role": "admin"})
    assert again.status_code == 409 and code_of(again) == "already_member"


# --- roles ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["member", "viewer"])
def test_only_managers_manage(user, join, role, db):
    guest, other = join(user, role), join(user)
    target = user_id(db, other)
    for call in (
        lambda: guest.post("/workspace/invitations", json={"email": "a@b.co", "role": "viewer"}),
        lambda: guest.put(f"/workspace/members/{target}", json={"role": "viewer"}),
        lambda: guest.delete(f"/workspace/members/{target}"),
        lambda: guest.put("/workspace", json={"name": "Mine"}),
    ):
        assert call().status_code == 403
    user.post("/workspace/invitations", json={"email": "pending@example.com", "role": "viewer"})
    seen = guest.get("/workspace").json()
    assert len(seen["members"]) == 3 and seen["invitations"] == []


def test_an_admin_cannot_reach_above_their_own_role(user, join, db):
    admin, member = join(user, "admin"), join(user)
    owner_id, admin_id, member_id = (user_id(db, u) for u in (user, admin, member))
    path = "/workspace/members/{}".format
    assert admin.put(path(member_id), json={"role": "owner"}).status_code == 403
    assert admin.put(path(admin_id), json={"role": "owner"}).status_code == 403
    assert admin.put(path(owner_id), json={"role": "viewer"}).status_code == 403
    assert admin.delete(path(owner_id)).status_code == 403
    assert admin.put(path(member_id), json={"role": "admin"}).status_code == 204
    assert user.put(path(member_id), json={"role": "owner"}).status_code == 204
    assert me(member)["role"] == "owner"


def test_the_last_owner_stays(user, join, db):
    admin = join(user, "admin")
    owner_id, admin_id = user_id(db, user), user_id(db, admin)
    demote = user.put(f"/workspace/members/{owner_id}", json={"role": "member"})
    assert demote.status_code == 409 and code_of(demote) == "last_owner"
    assert code_of(user.delete(f"/workspace/members/{owner_id}")) == "last_owner"
    assert user.put(f"/workspace/members/{admin_id}", json={"role": "owner"}).status_code == 204
    assert user.delete(f"/workspace/members/{owner_id}").status_code == 204
    # The person who left keeps a workspace of their own to sign in to.
    assert me(user)["role"] == "owner" and me(user)["workspace_id"] != me(admin)["workspace_id"]


def test_two_owners_cannot_demote_each_other_at_once(user, join, db):
    """Without the lock, both requests count two owners and the workspace ends up with none."""
    other = join(user, "admin")
    first, second = user_id(db, user), user_id(db, other)
    workspace = uuid.UUID(me(user)["workspace_id"])
    user.put(f"/workspace/members/{second}", json={"role": "owner"})
    barrier, statuses = threading.Barrier(2), []

    def demote(api, target):
        barrier.wait()
        response = api.put(f"/workspace/members/{target}", json={"role": "viewer"})
        statuses.append(response.status_code)

    threads = [
        threading.Thread(target=demote, args=pair) for pair in ((user, second), (other, first))
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(statuses) == [204, 403]
    roles = db.scalars(select(Membership.role).where(Membership.workspace_id == workspace)).all()
    assert sorted(roles) == ["owner", "viewer"]


def test_someone_demoted_while_inviting_cannot_finish(user, join, db, client):
    """The role was enough when the request came in, and no longer is when its turn comes."""
    admin = join(user, "admin")
    workspace, admin_id = uuid.UUID(me(user)["workspace_id"]), user_id(db, admin)
    guest, replies = client().register().email, []
    quotas.lock(db, workspace)

    def ask():
        body = {"email": guest, "role": "member"}
        replies.append(admin.post("/workspace/invitations", json=body))

    asking = threading.Thread(target=ask)
    asking.start()
    waiting = text(
        "select count(*) from pg_stat_activity "
        "where wait_event_type = 'Lock' and datname = current_database()"
    )
    deadline = time.monotonic() + 10
    with get_engine().connect() as other:
        while not other.scalar(waiting) and time.monotonic() < deadline:
            other.rollback()
            time.sleep(0.02)
        assert other.scalar(waiting) == 1
    db.execute(
        update(Membership)
        .where(Membership.workspace_id == workspace, Membership.user_id == admin_id)
        .values(role="viewer")
    )
    db.commit()
    asking.join()
    assert replies[0].status_code == 403
    assert db.scalar(select(Invitation.id).where(Invitation.email == guest)) is None


def test_removal_ends_access_at_once_and_members_may_leave(user, join, db):
    app_id = user.create_app()["id"]
    removed, leaver = join(user), join(user, "viewer")
    shared = me(user)["workspace_id"]
    assert removed.get(f"/applications/{app_id}").status_code == 200
    assert user.delete(f"/workspace/members/{user_id(db, removed)}").status_code == 204
    assert removed.get(f"/applications/{app_id}").status_code == 404
    named = removed.get("/applications", headers={"X-Workspace-Id": shared})
    assert named.status_code == 404
    assert me(removed)["role"] == "owner"  # back in their own workspace

    assert leaver.delete(f"/workspace/members/{user_id(db, leaver)}").status_code == 204
    assert leaver.get(f"/applications/{app_id}").status_code == 404
    assert len(user.get("/workspace").json()["members"]) == 1


def test_members_of_other_workspaces_cannot_be_touched(user, client, db):
    stranger = client().register()
    target = user_id(db, stranger)
    assert user.put(f"/workspace/members/{target}", json={"role": "viewer"}).status_code == 404
    assert user.delete(f"/workspace/members/{target}").status_code == 404
    assert me(stranger)["role"] == "owner"


def test_switching_workspaces(user, join, client):
    guest = join(user)
    own, shared = guest.get("/workspaces").json()
    assert not own["current"] and shared["current"]
    assert guest.post(f"/workspaces/{own['id']}/open").status_code == 204
    assert me(guest)["workspace_id"] == own["id"]

    stranger = client().register()
    assert stranger.post(f"/workspaces/{shared['id']}/open").status_code == 404
    before = me(stranger)["workspace_id"]
    # A forged or broken preference never opens someone else's workspace.
    for value in (shared["id"], "nonsense"):
        stranger.http.cookies.set("vibe_workspace", value)
        assert me(stranger)["workspace_id"] == before
        assert stranger.get("/workspace").json()["id"] == before


def test_renaming(user):
    assert user.put("/workspace", json={"name": "  Team  "}).status_code == 204
    assert me(user)["workspace_name"] == "Team"
    assert user.put("/workspace", json={"name": " "}).status_code == 422
    actions = [e["action"] for e in user.get("/activity").json()["items"]]
    assert actions[0] == "workspace.renamed"


# --- quotas ---------------------------------------------------------------------------------------


def used(api, name):
    return api.get("/workspace").json()["usage"][name]["used"]


def test_application_project_and_member_quotas(user, join, settings):
    settings(quota_applications=1, quota_builder_projects=1, quota_members=2)
    app_id = user.create_app()["id"]
    over = user.post("/applications", json={"name": "Two", "description": "x"})
    assert over.status_code == 409 and code_of(over) == "quota_reached"
    project = {"name": "Notes", "prompt": PROMPT}
    assert user.post("/builder/projects", json=project).status_code == 201
    assert code_of(user.post("/builder/projects", json=project)) == "quota_reached"
    # An open invitation takes a place, so accepting it can never pass the limit.
    join(user)
    body = {"email": "third@example.com", "role": "viewer"}
    assert code_of(user.post("/workspace/invitations", json=body)) == "quota_reached"
    # Deleting frees the place.
    assert user.delete(f"/applications/{app_id}").status_code == 204
    user.create_app()


def test_one_workspace_does_not_use_up_anothers_quota(user, client, settings):
    settings(quota_applications=1)
    user.create_app()
    client().register().create_app()


def test_storage_quota(user, settings, stored_files):
    app_id = user.create_app()["id"]
    data = make_zip({"a.txt": "a" * 500})
    assert user.upload(app_id, data).status_code == 201
    size = used(user, "storage_bytes")
    assert size == len(data)
    settings(quota_storage_bytes=int(size * 2) - 1)
    before = stored_files()
    over = user.upload(app_id, data)
    assert over.status_code == 409 and code_of(over) == "quota_reached"
    assert stored_files() == before  # the refused upload left nothing behind
    url = {"url": "https://shop.example.com"}
    assert user.post(f"/applications/{app_id}/sources/url", json=url).status_code == 201


def test_deleting_an_application_does_not_give_audits_back(user, settings, db):
    settings(quota_audits_per_day=1)
    app_id = user.create_app()["id"]
    user.upload(app_id, make_zip({"a.txt": "a"}))
    assert user.post(f"/applications/{app_id}/audits").status_code == 201
    db.execute(
        update(Audit).where(Audit.application_id == uuid.UUID(app_id)).values(state="cancelled")
    )
    db.commit()
    assert user.delete(f"/applications/{app_id}").status_code == 204

    other = user.create_app()["id"]
    user.upload(other, make_zip({"a.txt": "a"}))
    over = user.post(f"/applications/{other}/audits")
    assert over.status_code == 409 and code_of(over) == "quota_reached"
    assert used(user, "audits_today") == 1
    # The next day the count starts again.
    db.execute(
        update(UsageDay)
        .where(UsageDay.workspace_id == uuid.UUID(me(user)["workspace_id"]))
        .values(day=quotas.today() - timedelta(days=1))
    )
    db.commit()
    assert user.post(f"/applications/{other}/audits").status_code == 201


def test_quotas_hold_when_requests_arrive_together(user, app, settings):
    settings(quota_applications=2)
    barrier, statuses = threading.Barrier(6), []
    body = {"name": "Race", "description": "x"}

    def create():
        barrier.wait()
        statuses.append(user.post("/applications", json=body).status_code)

    threads = [threading.Thread(target=create) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(statuses) == [201, 201, 409, 409, 409, 409]


def test_model_spending_counts_for_30_days_and_stops_at_the_limit(user, run_builder, db):
    workspace = uuid.UUID(me(user)["workspace_id"])
    project = user.post("/builder/projects", json={"name": "Notes", "prompt": PROMPT}).json()
    run_builder(project["id"], provider=BuilderProvider())
    spent = Decimal(str(used(user, "model_usd_30_days")))
    assert spent > 0
    assert spent == Decimal(user.get(f"/builder/projects/{project['id']}").json()["spent_usd"])

    db.execute(
        update(UsageDay).where(UsageDay.workspace_id == workspace).values(model_usd=Decimal("99.9"))
    )
    db.commit()
    assert user.post(f"/builder/projects/{project['id']}/plan", json={}).status_code == 200
    provider = FakeProvider("{}")
    run_builder(project["id"], provider=provider)
    assert provider.calls == []
    after = user.get(f"/builder/projects/{project['id']}").json()
    assert after["error"] == "This workspace has reached its 30-day language model limit."

    old = quotas.today() - timedelta(days=quotas.MODEL_WINDOW_DAYS)
    db.execute(update(UsageDay).where(UsageDay.workspace_id == workspace).values(day=old))
    db.commit()
    assert used(user, "model_usd_30_days") == 0
    db.execute(
        update(UsageDay)
        .where(UsageDay.workspace_id == workspace)
        .values(day=old + timedelta(days=1))
    )
    db.commit()
    assert used(user, "model_usd_30_days") == pytest.approx(99.9)


def test_every_workspace_route_needs_a_session(client):
    c, checked = client(), 0
    for path, operations in c.http.app.openapi()["paths"].items():
        short = path.removeprefix("/api/v1")
        if not short.startswith(("/workspace", "/invitations")) or short == "/invitations/preview":
            continue
        for method in operations:
            url = re.sub(r"\{\w+\}", str(uuid.uuid4()), short)
            assert getattr(c, method)(url).status_code == 401, (method, short)
            checked += 1
    assert checked >= 9
