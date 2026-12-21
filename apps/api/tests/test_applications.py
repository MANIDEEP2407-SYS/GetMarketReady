import io
import threading
import zipfile

import httpx
import pytest

from conftest import make_zip
from vibe_audit.applications import intake
from vibe_audit.applications.routes import get_github
from vibe_audit.core.errors import AppError
from vibe_audit.core.settings import get_settings


def texts(application, kind):
    return [r["text"] for r in application["requirements"] if r["kind"] == kind]


def test_create_stores_context_in_order_without_duplicates(user):
    created = user.create_app(
        expected_features=["Search", "Checkout", "Search"], user_journeys=["Buy a shirt"]
    )
    fetched = user.get(f"/applications/{created['id']}").json()
    assert texts(fetched, "feature") == ["Search", "Checkout"]
    assert texts(fetched, "journey") == ["Buy a shirt"]


def test_update_keeps_ids_of_unchanged_requirements(user):
    app = user.create_app(expected_features=["Search", "Checkout"])
    ids = {r["text"]: r["id"] for r in app["requirements"]}
    body = {"name": "Shop 2", "description": "d", "expected_features": ["Checkout", "Wishlist"]}
    updated = user.put(f"/applications/{app['id']}", json=body).json()
    assert updated["name"] == "Shop 2"
    assert texts(updated, "feature") == ["Checkout", "Wishlist"]
    assert updated["requirements"][0]["id"] == ids["Checkout"]


def test_blank_name_is_reported_on_its_field(user):
    response = user.post("/applications", json={"name": "  ", "description": "x"})
    assert response.status_code == 422
    assert list(response.json()["error"]["fields"]) == ["name"]


# URLs


def test_url_is_normalised():
    assert intake.public_url(" HTTPS://Shop.Example.com:8443/a?b=1#frag ") == (
        "https://shop.example.com:8443/a?b=1",
        "shop.example.com",
    )
    assert intake.public_url("https://bücher.example")[1] == "xn--bcher-kva.example"


@pytest.mark.parametrize(
    "url",
    [
        "example.com",
        "ftp://example.com",
        "javascript:alert(1)",
        "http://localhost:3000",
        "http://app.localhost",
        "http://db.internal",
        "http://127.0.0.1",
        "http://127.1",
        "http://2130706433",
        "http://0x7f.0.0.0x1",
        "http://10.0.0.5",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[fd00::1]/",
        "https://user:pass@example.com",
        "https://example.com:99999",
        "https://exa mple.com",
    ],
)
def test_non_public_urls_are_rejected(url):
    with pytest.raises(AppError):
        intake.public_url(url)


# GitHub


@pytest.fixture
def github(app):
    """GitHub's API, faked at the transport so that request building is still exercised."""
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.decode()
        seen.append(path)
        repo = {
            "full_name": "octo/repo",
            "default_branch": "main",
            "private": False,
            "language": "Python",
        }
        moved = {"location": "https://api.github.com/repositories/7"}
        routes = {
            "/repos/octo/repo": (200, repo),
            "/repos/octo/old-name": (301, {}, moved),
            "/repositories/7": (200, repo),
            "/repos/octo/elsewhere": (301, {}, {"location": "https://evil.example.com/repo"}),
            "/repos/octo/repo/commits/main": (200, {"sha": "a" * 40}),
            "/repos/octo/repo/commits/feature%2Fx": (200, {"sha": "b" * 40}),
            "/repos/octo/limited": (403, {}),
            "/repos/octo/down": (500, {}),
        }
        status, body, *headers = routes.get(path, (404, {}))
        return httpx.Response(status, json=body, headers=headers[0] if headers else None)

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.github.com")
    app.dependency_overrides[get_github] = lambda: client
    yield seen
    del app.dependency_overrides[get_github]


def add_repo(user, repository, **extra):
    app_id = user.create_app()["id"]
    body = {"repository": repository} | extra
    return user.post(f"/applications/{app_id}/sources/github", json=body)


@pytest.mark.parametrize("repository", ["octo/repo", "https://github.com/octo/repo.git"])
def test_github_source_is_pinned_to_a_commit(user, github, repository):
    source = add_repo(user, repository).json()
    assert source["label"] == "octo/repo"
    assert source["facts"]["commit_sha"] == "a" * 40


def test_renamed_repositories_are_pinned_under_their_new_name(user, github):
    source = add_repo(user, "octo/old-name").json()
    assert (source["label"], source["facts"]["commit_sha"]) == ("octo/repo", "a" * 40)
    assert github == ["/repos/octo/old-name", "/repositories/7", "/repos/octo/repo/commits/main"]


def test_github_branch_names_are_escaped(user, github):
    assert add_repo(user, "octo/repo", ref="feature/x").json()["facts"]["commit_sha"] == "b" * 40
    assert add_repo(user, "octo/repo", ref="x/../../../../user").status_code == 422
    assert github[-1] == "/repos/octo/repo/commits/x%2F..%2F..%2F..%2F..%2Fuser"


@pytest.mark.parametrize(
    ("repository", "status", "code"),
    [
        ("octo/missing", 422, "repository_not_found"),
        ("octo/limited", 503, "github_rate_limited"),
        ("octo/down", 502, "github_unreachable"),
        ("octo/elsewhere", 502, "unexpected_redirect"),
        ("https://gitlab.com/octo/repo", 422, "invalid_repository"),
        ("octo/..", 422, "invalid_repository"),
    ],
)
def test_github_failures_are_explained(user, github, repository, status, code):
    response = add_repo(user, repository)
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


# Uploads


def test_archive_is_inventoried_stored_and_deleted(user, stored_files):
    app_id = user.create_app()["id"]
    data = make_zip({"src/a.py": b"print(1)", "src/b.py": b"", "README": b"hi"})
    source = user.upload(app_id, data, name="..\\..\\evil.zip").json()
    assert source["label"] == "evil.zip"
    assert source["facts"]["file_count"] == 3
    assert source["facts"]["extensions"] == {".py": 2, "(none)": 1}
    assert source["size_bytes"] == len(data)
    assert source["id"] in stored_files()

    assert user.delete(f"/applications/{app_id}/sources/{source['id']}").status_code == 204
    assert source["id"] not in stored_files()


def test_deleting_an_application_removes_its_files(user, stored_files):
    app_id = user.create_app(expected_features=["Search"])["id"]
    source = user.upload(app_id, b"# Requirements", kind="document", name="prd.md").json()
    assert source["id"] in stored_files()
    assert user.delete(f"/applications/{app_id}").status_code == 204
    assert source["id"] not in stored_files()
    assert user.get(f"/applications/{app_id}").status_code == 404
    assert user.get("/activity").json()["items"][0]["action"] == "application.deleted"


def zip_with(name="a.txt", *, mode=None, flags=0):
    buffer = io.BytesIO()
    info = zipfile.ZipInfo(name)
    if mode:
        info.external_attr = mode << 16
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(info, b"target")
    data = bytearray(buffer.getvalue())
    if flags:
        directory = data.rfind(b"PK\x01\x02")
        data[directory + 8] |= flags
    return bytes(data)


HUGE_DIRECTORY = b"PK\x05\x06" + b"\x00" * 8 + b"\xff" * 4 + b"\x00" * 6


def test_symbolic_links_are_accepted_because_nothing_is_extracted(user):
    """The audit skips them without reading them (test_audits)."""
    app_id = user.create_app()["id"]
    assert user.upload(app_id, zip_with("link", mode=0o120777)).status_code == 201


@pytest.mark.parametrize(
    ("data", "message"),
    [
        pytest.param(b"not a zip", "readable", id="junk"),
        pytest.param(b"PK\x05\x06" + b"\x00" * 18, "empty", id="empty"),
        pytest.param(zip_with("../../etc/passwd"), "unsafe", id="traversal"),
        pytest.param(zip_with("/etc/passwd"), "unsafe", id="absolute"),
        pytest.param(zip_with("C:/Windows/x"), "unsafe", id="drive"),
        pytest.param(zip_with(flags=1), "Password", id="encrypted"),
        pytest.param(make_zip({"bomb": b"\0" * 20_000_000}), "suspiciously", id="bomb"),
        pytest.param(HUGE_DIRECTORY, "too many", id="huge-directory"),
    ],
)
def test_dangerous_archives_are_rejected_and_not_stored(user, stored_files, data, message):
    app_id = user.create_app()["id"]
    before = stored_files()
    response = user.upload(app_id, data)
    assert response.status_code == 422
    assert message in response.json()["error"]["fields"]["file"]
    assert stored_files() == before


def test_document_type_and_size_limits(user):
    app_id = user.create_app()["id"]
    assert user.upload(app_id, b"MZ", kind="document", name="setup.exe").status_code == 422
    assert user.upload(app_id, b"", kind="document", name="a.md").status_code == 422
    big = b"x" * (10 * 1024 * 1024 + 1)
    assert user.upload(app_id, big, kind="document", name="a.md").status_code == 413


def test_oversized_bodies_are_stopped_without_a_declared_length(user):
    def chunks():
        for _ in range(3):
            yield b"x" * 1024 * 1024

    headers = {"Content-Type": "application/json"}
    response = user.post("/applications", content=chunks(), headers=headers)
    assert response.status_code == 413


def test_source_limit_holds_under_concurrency(user, app):
    limited = get_settings().model_copy(update={"max_sources_per_application": 3})
    app.dependency_overrides[get_settings] = lambda: limited
    try:
        app_id = user.create_app()["id"]
        statuses = []

        def add(n):
            body = {"url": f"https://s{n}.example.com"}
            response = user.post(f"/applications/{app_id}/sources/url", json=body)
            statuses.append(response.status_code)

        threads = [threading.Thread(target=add, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        del app.dependency_overrides[get_settings]
    assert sorted(statuses) == [201] * 3 + [409] * 5


# Consent


@pytest.fixture
def grant(user):
    version = user.get("/applications/authorization-statement").json()["version"]

    def send(app_id, **overrides):
        body = {"target_host": "shop.example.com", "statement_version": version, "accepted": True}
        return user.post(f"/applications/{app_id}/authorizations", json=body | overrides)

    return send


def add_url(user, app_id, url="https://shop.example.com/"):
    return user.post(f"/applications/{app_id}/sources/url", json={"url": url}).json()


def test_consent_is_explicit_scoped_and_revocable(user, grant):
    app_id = user.create_app()["id"]
    assert grant(app_id).status_code == 422  # host not submitted
    add_url(user, app_id)
    assert user.get(f"/applications/{app_id}").json()["authorizations"] == []  # never implied
    assert grant(app_id, accepted=False).status_code == 422
    assert grant(app_id, statement_version="old").status_code == 409
    assert grant(app_id, valid_days=365).status_code == 422

    consent = grant(app_id)
    assert consent.status_code == 201
    assert consent.json()["granted_by_email"] == user.email
    assert grant(app_id).status_code == 409  # already active

    path = f"/applications/{app_id}/authorizations/{consent.json()['id']}/revoke"
    assert user.post(path).json()["revoked_at"]
    assert grant(app_id).status_code == 201


def test_consent_ends_when_its_last_url_is_removed(user, grant):
    app_id = user.create_app()["id"]
    first, second = add_url(user, app_id), add_url(user, app_id, "https://shop.example.com/b")
    grant(app_id)

    def revoked():
        return user.get(f"/applications/{app_id}").json()["authorizations"][0]["revoked_at"]

    user.delete(f"/applications/{app_id}/sources/{first['id']}")
    assert revoked() is None
    user.delete(f"/applications/{app_id}/sources/{second['id']}")
    assert revoked()


def test_url_query_strings_stay_out_of_the_activity_log(user):
    app_id = user.create_app()["id"]
    add_url(user, app_id, "https://shop.example.com/?token=s3cret")
    assert "s3cret" not in user.get("/activity").text
