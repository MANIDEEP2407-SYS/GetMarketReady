"""Operator commands: python -m vibe_audit.ops <command>

    new-key                 print a new encryption key
    migrate                 bring the database schema up to date
    rotate-keys             encrypt everything again under the first key in VIBE_ENCRYPTION_KEYS
    backup <folder>         write the database and all stored files to a new folder
    check-backup <folder>   verify a backup without restoring it
    restore <folder>        load a backup into an empty database and an empty store
    prune                   delete expired links, old sign-in attempts and ended sessions

See docs/operations.md for when to use each one.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

from psycopg.conninfo import conninfo_to_dict
from sqlalchemy import Engine, delete, or_, select, text
from sqlalchemy.orm import Session

from vibe_audit.applications.models import Source
from vibe_audit.builder.models import BuilderCheckpoint
from vibe_audit.ci.models import CiRun
from vibe_audit.core import registry  # noqa: F401  (loads every model)
from vibe_audit.core.crypto import DecryptionError, KeyRing, get_key_ring, new_key
from vibe_audit.core.database import get_engine
from vibe_audit.core.settings import Settings, get_settings
from vibe_audit.identity.models import AccountToken, LoginAttempt, User, UserSession
from vibe_audit.storage.encrypted import EncryptedObjectStore
from vibe_audit.storage.objects import LocalObjectStore, ObjectStore, get_object_store

FORMAT = 1
MANIFEST = "manifest.json"
DATABASE = "database"
OBJECTS = "objects"
STORED = (Source, BuilderCheckpoint, CiRun)  # tables that name a stored file


class OpsError(Exception):
    """Shown to the operator as one line."""


def _keys() -> KeyRing:
    keys = get_key_ring()
    if keys is None:
        raise OpsError("VIBE_ENCRYPTION_KEYS is not set.")
    return keys


# --- key rotation ---------------------------------------------------------------------------------


def rotate_keys(engine: Engine, store: ObjectStore, keys: KeyRing) -> tuple[int, list[str]]:
    """Re-encrypt what is not under the current key. Safe to stop and run again, and to run while
    the application is up, as long as every process already has the new key."""
    done, failed = 0, []
    if not isinstance(store, EncryptedObjectStore):
        raise OpsError("The object store is not encrypted.")
    for key in list(store.keys()):
        try:
            if store.is_current(key):
                continue
            with store.open(key) as data:
                store.put(key, data)
            done += 1
        except FileNotFoundError:
            continue  # deleted in the meantime
        except DecryptionError as error:
            failed.append(f"object {key}: {error}")
    with Session(engine) as db:
        for user_id in db.scalars(select(User.id).where(User.totp_secret.is_not(None))).all():
            user = db.scalar(select(User).where(User.id == user_id).with_for_update())
            if user and user.totp_secret:
                context = f"totp:{user.id}"
                try:
                    if keys.key_id(user.totp_secret) != keys.current:
                        secret = keys.decrypt(user.totp_secret, context)
                        user.totp_secret = keys.encrypt(secret, context)
                        done += 1
                except DecryptionError as error:
                    failed.append(f"two-step secret of user {user_id}: {error}")
            db.commit()
    return done, failed


# --- backup and restore ---------------------------------------------------------------------------


def _postgres(tool: str, url: str, settings: Settings) -> tuple[str, dict[str, str]]:
    """The program and its environment. The password goes in there, not on the command line, where
    every user of the machine could read it."""
    folder = str(settings.postgres_bin) if settings.postgres_bin else None
    program = shutil.which(tool, path=folder)
    if program is None:
        raise OpsError(f"{tool} was not found. Install the PostgreSQL client tools.")
    names = {
        "host": "PGHOST",
        "port": "PGPORT",
        "user": "PGUSER",
        "password": "PGPASSWORD",
        "dbname": "PGDATABASE",
        "sslmode": "PGSSLMODE",
        "sslrootcert": "PGSSLROOTCERT",
    }
    parts = conninfo_to_dict(url.replace("postgresql+psycopg://", "postgresql://", 1))
    if unknown := parts.keys() - names.keys():
        raise OpsError(f"Unsupported database URL options: {', '.join(sorted(unknown))}.")
    return program, os.environ | {names[k]: str(v) for k, v in parts.items() if v is not None}


def _same_version(program: str, engine: Engine) -> None:
    """Newer tools write settings that an older server refuses. The backup would look intact and
    fail only when it is needed."""
    found = subprocess.run([program, "--version"], capture_output=True, text=True)  # noqa: S603
    tool = re.search(r"\(PostgreSQL\) (\d+)", found.stdout)
    with engine.connect() as db:
        server = int(db.scalar(text("show server_version_num"))) // 10000
    if tool is None or int(tool[1]) != server:
        raise OpsError(
            f"{Path(program).stem} is version {tool[1] if tool else 'unknown'} and the server is "
            f"version {server}. Install the version {server} client tools, or name their folder "
            "in VIBE_POSTGRES_BIN."
        )


def _digest(data: BinaryIO) -> str:
    return hashlib.file_digest(data, "sha256").hexdigest()


def _folder_store(folder: Path, keys: KeyRing) -> EncryptedObjectStore:
    return EncryptedObjectStore(LocalObjectStore(folder), keys, allow_plain=False)


def _sealed(store: ObjectStore) -> ObjectStore:
    if not isinstance(store, EncryptedObjectStore):
        raise OpsError("The object store is not encrypted.")
    return store.inner


def backup(folder: Path, engine: Engine, store: ObjectStore, keys: KeyRing) -> dict[str, Any]:
    """The database first: a file it names is then either copied, or was deleted meanwhile."""
    settings = get_settings()
    inner = _sealed(store)
    program, environment = _postgres("pg_dump", settings.database_url, settings)
    _same_version(program, engine)
    try:
        folder.mkdir(parents=True)
    except FileExistsError:
        raise OpsError(f"{folder} already exists. Choose a new folder.") from None
    with engine.connect() as db:
        revision = db.scalar(text("select version_num from alembic_version"))

    dump = subprocess.Popen(  # noqa: S603
        [program, "--format=custom", "--no-owner", "--no-privileges"],
        env=environment,
        stdout=subprocess.PIPE,
    )
    assert dump.stdout  # noqa: S101
    with dump.stdout:
        # Holds addresses and password hashes, so it is encrypted like everything else.
        _folder_store(folder, keys).put(DATABASE, dump.stdout)
    if dump.wait() != 0:
        raise OpsError("pg_dump failed; this backup is not usable.")

    target, objects = LocalObjectStore(folder / OBJECTS), {}
    for key in inner.keys():  # noqa: SIM118 (a store is not a dict)
        try:
            with inner.open(key) as data:
                objects[key] = target.put(key, data).sha256
        except FileNotFoundError:
            continue
    with (folder / DATABASE).open("rb") as data:
        manifest = {
            "format": FORMAT,
            "created_at": datetime.now(UTC).isoformat(),
            "schema": revision,
            "encryption_key_id": keys.current,
            "database_sha256": _digest(data),
            "objects": objects,
        }
    # Written last: a folder without it is an unfinished backup.
    (folder / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def check_backup(folder: Path, keys: KeyRing) -> dict[str, Any]:
    """Every file is there, unchanged, and can be decrypted with the keys we have."""
    try:
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise OpsError(f"{folder} is not a finished backup: it has no {MANIFEST}.") from None
    if manifest.get("format") != FORMAT:
        raise OpsError("This backup was made by a different version of this command.")
    raw = {DATABASE: (folder, manifest["database_sha256"])}
    raw |= {k: (folder / OBJECTS, sha256) for k, sha256 in manifest["objects"].items()}
    problems = []
    for key, (root, sha256) in raw.items():
        try:
            with LocalObjectStore(root).open(key) as data:
                if _digest(data) != sha256:
                    problems.append(f"{key} was altered")
                    continue
            for _ in _folder_store(root, keys).chunks(key):
                pass
        except FileNotFoundError:
            problems.append(f"{key} is missing")
        except DecryptionError as error:
            problems.append(f"{key}: {error}")
    if problems:
        more = f" and {len(problems) - 5} more" if len(problems) > 5 else ""
        raise OpsError(f"The backup is damaged: {'; '.join(problems[:5])}{more}.")
    return manifest


def missing_files(engine: Engine, store: ObjectStore) -> list[str]:
    """Files that the database names and the store does not have."""
    have = set(store.keys())
    with Session(engine) as db:
        named = {
            key
            for model in STORED
            for key in db.scalars(select(model.storage_key).where(model.storage_key.is_not(None)))
        }
    return sorted(named - have)


def restore(
    folder: Path,
    engine: Engine,
    store: ObjectStore,
    keys: KeyRing,
    migrate: Callable[[str], None],
) -> tuple[dict[str, Any], list[str]]:
    settings = get_settings()
    inner = _sealed(store)
    program, environment = _postgres("pg_restore", settings.database_url, settings)
    _same_version(program, engine)
    manifest = check_backup(folder, keys)
    with engine.connect() as db:
        tables = db.scalar(
            text("select count(*) from information_schema.tables where table_schema = 'public'")
        )
    if tables:
        raise OpsError("The database is not empty. Restore into a new one.")
    if next(iter(inner.keys()), None) is not None:
        raise OpsError("The object store is not empty. Restore into a new one.")

    # A file without a name rather than a pipe: pg_restore seeks in its input, and on Windows it
    # misreads pipes. It is gone when closed, and nothing is loaded until all of it was genuine.
    with tempfile.TemporaryFile() as plain:
        for chunk in _folder_store(folder, keys).chunks(DATABASE):
            plain.write(chunk)
        plain.seek(0)
        loaded = subprocess.run(  # noqa: S603
            [
                program,
                f"--dbname={environment['PGDATABASE']}",
                "--no-owner",
                "--no-privileges",
                "--exit-on-error",
                "--single-transaction",
            ],
            env=environment,
            stdin=plain,
        )
    if loaded.returncode != 0:
        raise OpsError("pg_restore failed. The database was left empty.")
    source = LocalObjectStore(folder / OBJECTS)
    for key in manifest["objects"]:
        with source.open(key) as data:
            inner.put(key, data)
    engine.dispose()
    migrate(settings.database_url)  # the backup may be older than this version
    return manifest, missing_files(engine, store)


# --- clean-up -------------------------------------------------------------------------------------


def prune(engine: Engine, days: int = 30) -> dict[str, int]:
    """Records that no longer do anything but still hold addresses."""
    now = datetime.now(UTC)
    old = now - timedelta(days=days)
    statements = {
        "sign-in attempts": delete(LoginAttempt).where(LoginAttempt.at < old),
        "emailed links": delete(AccountToken).where(AccountToken.expires_at < now),
        "ended sessions": delete(UserSession).where(
            or_(UserSession.expires_at < old, UserSession.revoked_at < old)
        ),
    }
    with Session(engine) as db:
        counts = {name: db.execute(s).rowcount for name, s in statements.items()}
        db.commit()
    return counts


def main(arguments: list[str] | None = None) -> int:
    from vibe_audit.dev import migrate

    parser = argparse.ArgumentParser(prog="python -m vibe_audit.ops")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("new-key", "migrate", "rotate-keys", "prune"):
        commands.add_parser(name)
    for name in ("backup", "check-backup", "restore"):
        commands.add_parser(name).add_argument("folder", type=Path)
    args = parser.parse_args(arguments)

    try:
        if args.command == "new-key":
            print(new_key())
        elif args.command == "migrate":
            migrate(get_settings().database_url)
            print("The database schema is up to date.")
        elif args.command == "prune":
            for name, count in prune(get_engine()).items():
                print(f"Deleted {count} {name}.")
        elif args.command == "rotate-keys":
            keys = _keys()
            done, failed = rotate_keys(get_engine(), get_object_store(), keys)
            print(f"{done} items were encrypted again under the key '{keys.current}'.")
            for problem in failed:
                print(f"Not rotated: {problem}", file=sys.stderr)
            if failed:
                print("Keep the old key until these are resolved.", file=sys.stderr)
                return 1
        elif args.command == "backup":
            made = backup(args.folder, get_engine(), get_object_store(), _keys())
            print(f"Backed up the database and {len(made['objects'])} files to {args.folder}.")
            print("The encryption keys are not in it. Without them it cannot be restored.")
        elif args.command == "check-backup":
            made = check_backup(args.folder, _keys())
            print(f"Intact: the database and {len(made['objects'])} files, {made['created_at']}.")
        elif args.command == "restore":
            made, missing = restore(args.folder, get_engine(), get_object_store(), _keys(), migrate)
            print(f"Restored the database and {len(made['objects'])} files.")
            for key in missing:
                print(f"Named by the database but not in the backup: {key}", file=sys.stderr)
    except OpsError as error:
        print(error, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
