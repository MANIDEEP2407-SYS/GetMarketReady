"""Milestone 9: key rotation, backup, restore and clean-up."""

import io
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from conftest import make_zip
from vibe_audit import ops
from vibe_audit.core.crypto import DecryptionError, KeyRing, get_key_ring, new_key
from vibe_audit.core.database import get_engine, normalise_url
from vibe_audit.core.settings import get_settings
from vibe_audit.dev import migrate
from vibe_audit.identity.models import AccountToken, LoginAttempt, User, UserSession
from vibe_audit.storage.encrypted import EncryptedObjectStore
from vibe_audit.storage.objects import LocalObjectStore, get_object_store


def postgres_bin():
    if os.environ.get("VIBE_TEST_DATABASE_URL"):
        return None  # a real server: use the tools on the PATH
    import pixeltable_pgserver

    [folder] = Path(pixeltable_pgserver.__file__).parent.glob("pginstall/bin")
    return folder


class Deployment:
    """A database and store of its own, driven through the command line entry point."""

    def __init__(self, database, root, monkeypatch):
        self.admin, self.root, self.patch = database, root, monkeypatch
        self.name = f"vibe_ops_{uuid.uuid4().hex[:10]}"
        with psycopg.connect(database, autocommit=True) as connection:
            connection.execute(f"create database {self.name}")
        self.url = database.rsplit("/", 1)[0] + f"/{self.name}"
        self.engine = create_engine(normalise_url(self.url))
        self.store_root = root / self.name

    def use(self, keys):
        self.keys = KeyRing.parse(keys)
        self.store = EncryptedObjectStore(
            LocalObjectStore(self.store_root), self.keys, allow_plain=False
        )
        update = {"database_url": self.url, "postgres_bin": postgres_bin()}
        settings = get_settings().model_copy(update=update)
        for name, value in {
            "get_settings": settings,
            "get_engine": self.engine,
            "get_object_store": self.store,
            "get_key_ring": self.keys,
        }.items():
            self.patch.setattr(ops, name, lambda value=value: value)
        return self

    def fill(self):
        """One account with two-step sign-in, and two stored files, one of them named by it."""
        with Session(self.engine) as db:
            user = User(email="a@example.com", display_name="A", password_hash="hash-of-a")
            db.add(user)
            db.flush()
            self.user_id = user.id
            user.totp_secret = self.keys.encrypt(b"totp secret", f"totp:{user.id}")
            db.commit()
        self.store.put("w/one", io.BytesIO(b"first file"))
        self.store.put("w/two", io.BytesIO(b"x" * 2_500_000))

    def secret(self):
        with Session(self.engine) as db:
            user = db.get(User, self.user_id)
            return self.keys.decrypt(user.totp_secret, f"totp:{user.id}")

    def close(self):
        self.engine.dispose()
        with psycopg.connect(self.admin, autocommit=True) as connection:
            connection.execute(f"drop database if exists {self.name} with (force)")


@pytest.fixture
def deployment(database, tmp_path, monkeypatch):
    made = []

    def make(keys, *, empty=False):
        made.append(Deployment(database, tmp_path, monkeypatch).use(keys))
        if not empty:
            migrate(made[-1].url)
            made[-1].fill()
        return made[-1]

    yield make
    for d in made:
        d.close()


# --- backup and restore ---------------------------------------------------------------------------


def test_a_backup_restores_into_an_empty_installation(deployment, tmp_path, capfd):
    keys = f"k1:{new_key()}"
    old, folder = deployment(keys), tmp_path / "backup"
    assert ops.main(["backup", str(folder)]) == 0
    assert ops.main(["check-backup", str(folder)]) == 0
    written = b"".join(p.read_bytes() for p in folder.rglob("*") if p.is_file())
    for private in (b"a@example.com", b"hash-of-a", b"first file", keys.split(":")[1].encode()):
        assert private not in written

    new = deployment(keys, empty=True)
    new.user_id = old.user_id
    assert ops.main(["restore", str(folder)]) == 0
    out = capfd.readouterr()
    assert "Restored the database and 2 files." in out.out and "Named by" not in out.err
    assert new.secret() == b"totp secret"
    assert new.store.open("w/one").read() == b"first file"
    assert new.store.open("w/two").read() == b"x" * 2_500_000
    with new.engine.connect() as after, old.engine.connect() as before:
        for query in (
            "select version_num from alembic_version",
            "select count(*) from pg_constraint where connamespace = 'public'::regnamespace",
            "select count(*) from pg_indexes where schemaname = 'public'",
            "select count(*) from pg_trigger where not tgisinternal",
        ):
            found = [c.exec_driver_sql(query).scalar() for c in (before, after)]
            assert found[0] == found[1] and found[0], query

    # A second restore would mix two installations.
    assert ops.main(["restore", str(folder)]) == 2
    assert "not empty" in capfd.readouterr().err


def test_restore_refuses_a_store_that_has_files(deployment, tmp_path, capfd):
    keys, folder = f"k1:{new_key()}", tmp_path / "backup"
    deployment(keys)
    ops.main(["backup", str(folder)])
    new = deployment(keys, empty=True)
    new.store.put("w/other", io.BytesIO(b"someone else's"))
    assert ops.main(["restore", str(folder)]) == 2
    assert "object store is not empty" in capfd.readouterr().err
    with new.engine.connect() as db:
        query = "select count(*) from information_schema.tables where table_schema = 'public'"
        assert db.exec_driver_sql(query).scalar() == 0


def test_restore_refuses_a_database_that_has_tables(deployment, tmp_path, capfd):
    """On its own: here the store is empty, so only the database can be the reason."""
    keys, folder = f"k1:{new_key()}", tmp_path / "backup"
    deployment(keys)
    ops.main(["backup", str(folder)])
    new = deployment(keys, empty=True)
    migrate(new.url)
    assert ops.main(["restore", str(folder)]) == 2
    assert "database is not empty" in capfd.readouterr().err
    assert list(new.store.keys()) == []


@pytest.mark.parametrize("damage", ["altered", "missing", "unfinished", "wrong key", "bad dump"])
def test_a_damaged_backup_is_refused_before_anything_changes(deployment, tmp_path, capfd, damage):
    keys, folder = f"k1:{new_key()}", tmp_path / "backup"
    deployment(keys)
    ops.main(["backup", str(folder)])
    stored = folder / "objects" / "w" / "two"
    if damage == "altered":
        data = bytearray(stored.read_bytes())
        data[-1] ^= 1
        stored.write_bytes(data)
    elif damage == "missing":
        stored.unlink()
    elif damage == "unfinished":
        (folder / "manifest.json").unlink()
    elif damage == "wrong key":
        keys = f"k1:{new_key()}"
    else:  # cut off, with a manifest that agrees
        dump = folder / "database"
        dump.write_bytes(dump.read_bytes()[:-20])
        manifest = json.loads((folder / "manifest.json").read_text())
        with dump.open("rb") as f:
            manifest["database_sha256"] = ops._digest(f)
        (folder / "manifest.json").write_text(json.dumps(manifest))
    new = deployment(keys, empty=True)
    assert ops.main(["check-backup", str(folder)]) == 2
    assert ops.main(["restore", str(folder)]) == 2
    assert "backup" in capfd.readouterr().err
    assert list(new.store.keys()) == []
    with new.engine.connect() as db:
        query = "select count(*) from information_schema.tables where table_schema = 'public'"
        assert db.exec_driver_sql(query).scalar() == 0


def test_a_failed_dump_leaves_no_usable_backup(deployment, tmp_path, capfd):
    old, folder = deployment(f"k1:{new_key()}"), tmp_path / "backup"
    broken = ops.get_settings().model_copy(update={"database_url": old.url + "_missing"})
    old.patch.setattr(ops, "get_settings", lambda: broken)
    assert ops.main(["backup", str(folder)]) == 2
    assert "not usable" in capfd.readouterr().err
    assert ops.main(["check-backup", str(folder)]) == 2
    assert ops.main(["backup", str(folder)]) == 2  # and it never writes into an existing folder
    assert "already exists" in capfd.readouterr().err


@pytest.mark.parametrize("command", ["backup", "restore"])
@pytest.mark.parametrize("version", ["18.1 (Ubuntu 18.1-1)", "15.9", ""])
def test_tools_of_another_version_are_refused(deployment, tmp_path, capfd, command, version):
    """With newer tools a backup looked intact and could not be restored."""
    keys, folder = f"k1:{new_key()}", tmp_path / "backup"
    d = deployment(keys)
    if command == "restore":
        assert ops.main(["backup", str(folder)]) == 0
        d = deployment(keys, empty=True)
    run = subprocess.run

    def other_version(arguments, **options):
        if arguments[1:] == ["--version"]:
            line = f"pg_tool (PostgreSQL) {version}\n" if version else ""
            return subprocess.CompletedProcess(arguments, 0, stdout=line)
        return run(arguments, **options)

    d.patch.setattr(ops.subprocess, "run", other_version)
    capfd.readouterr()
    assert ops.main([command, str(folder)]) == 2
    err = capfd.readouterr().err
    assert f"is version {version[:2] or 'unknown'} and the server is version 16" in err
    if command == "backup":
        assert not folder.exists()
    else:
        assert list(d.store.keys()) == []


def test_the_password_is_not_on_the_command_line():
    settings = get_settings().model_copy(update={"postgres_bin": postgres_bin()})
    url = "postgresql://vibe:s3cret@db:5433/vibe_audit?sslmode=require"
    program, environment = ops._postgres("pg_dump", url, settings)
    assert "s3cret" not in program and environment["PGPASSWORD"] == "s3cret"
    names = ("PGHOST", "PGPORT", "PGUSER", "PGDATABASE", "PGSSLMODE")
    assert [environment[n] for n in names] == ["db", "5433", "vibe", "vibe_audit", "require"]


def test_files_the_database_names_are_reported_when_missing(user, stored_files):
    app_id = user.create_app()["id"]
    user.upload(app_id, make_zip({"a.txt": b"a"}))
    store = get_object_store()
    assert get_key_ring()
    [name] = [
        s["id"]
        for s in user.get(f"/applications/{app_id}").json()["sources"]
        if s["kind"] == "archive"
    ]
    key = f"{user.get('/auth/me').json()['workspace_id']}/{name}"
    assert key not in ops.missing_files(get_engine(), store)
    store.delete(key)
    assert key in ops.missing_files(get_engine(), store)


# --- key rotation ---------------------------------------------------------------------------------


def test_rotation_lets_the_old_key_go(deployment, capfd):
    first, second = f"k1:{new_key()}", f"k2:{new_key()}"
    d = deployment(first)
    d.use(f"{second},{first}")
    assert d.secret() == b"totp secret"
    assert ops.main(["rotate-keys"]) == 0
    assert "3 items" in capfd.readouterr().out
    assert ops.main(["rotate-keys"]) == 0
    assert "0 items" in capfd.readouterr().out

    d.use(second)  # the old key is gone for good
    assert d.secret() == b"totp secret"
    assert d.store.open("w/one").read() == b"first file"
    assert d.store.open("w/two").read() == b"x" * 2_500_000


def test_rotation_reports_what_it_could_not_read(deployment, capfd):
    first, second, lost = (f"{n}:{new_key()}" for n in ("k1", "k2", "k0"))
    d = deployment(first)
    d.use(lost).store.put("w/lost", io.BytesIO(b"?"))
    LocalObjectStore(d.store_root).put("w/planted", io.BytesIO(b"never encrypted"))
    d.use(f"{second},{first}")
    assert ops.main(["rotate-keys"]) == 1
    err = capfd.readouterr().err
    assert "w/lost" in err and "w/planted" in err and "Keep the old key" in err
    # A planted file is not made genuine by encrypting it.
    with pytest.raises(DecryptionError):
        d.store.open("w/planted")


# --- the rest -------------------------------------------------------------------------------------


def test_prune_removes_only_what_no_longer_matters(deployment, capfd):
    d, now = deployment(f"k1:{new_key()}"), datetime.now(UTC)
    old, recent = now - timedelta(days=31), now - timedelta(days=1)
    soon = now + timedelta(hours=1)
    with Session(d.engine) as db:
        for name, at in (("old", old), ("recent", recent)):
            db.add(LoginAttempt(kind="login", email_hash=name, ip="10.0.0.1", at=at))
        for name, revoked, expires in (
            ("active", None, soon),
            ("just-ended", recent, soon),
            ("long-ended", old, soon),
            ("long-expired", None, old),
        ):
            db.add(
                UserSession(
                    user_id=d.user_id, token_hash=name, revoked_at=revoked, expires_at=expires
                )
            )
        for name, expires in (("live", soon), ("dead", recent)):
            db.add(
                AccountToken(
                    user_id=d.user_id,
                    purpose="reset_password",
                    email="a@example.com",
                    token_hash=name,
                    expires_at=expires,
                )
            )
        db.commit()
    assert ops.main(["prune"]) == 0
    assert "Deleted 2 ended sessions." in capfd.readouterr().out
    with Session(d.engine) as db:
        assert db.scalars(select(LoginAttempt.email_hash)).all() == ["recent"]
        assert set(db.scalars(select(UserSession.token_hash))) == {"active", "just-ended"}
        assert db.scalars(select(AccountToken.token_hash)).all() == ["live"]


def test_the_command_line_runs():
    run = subprocess.run(
        [sys.executable, "-m", "vibe_audit.ops", "new-key"],
        capture_output=True,
        encoding="utf-8",
        check=True,
    )
    KeyRing.parse(f"k1:{run.stdout.strip()}")
