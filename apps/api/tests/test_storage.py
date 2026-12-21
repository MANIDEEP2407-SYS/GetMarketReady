"""Milestone 9: encryption at rest, and the S3 driver (against moto, an S3 stand-in)."""

import base64
import hashlib
import io
import os
import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from conftest import make_zip
from vibe_audit.applications.models import Source
from vibe_audit.core.crypto import DecryptionError, KeyRing, new_key
from vibe_audit.core.settings import Settings
from vibe_audit.storage.encrypted import CHUNK, EncryptedObjectStore
from vibe_audit.storage.objects import LocalObjectStore, get_object_store


def ring(*ids, **keys):
    return KeyRing.parse(",".join(f"{i}:{keys.get(i) or new_key()}" for i in ids))


@pytest.fixture
def s3(monkeypatch):
    from moto import mock_aws

    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "testing")
    with mock_aws():
        from vibe_audit.storage.s3 import S3ObjectStore

        store = S3ObjectStore("audits", region="us-east-1")
        store.client.create_bucket(Bucket="audits")
        yield store


@pytest.fixture(params=["local", "s3", "local encrypted", "s3 encrypted"])
def store(request, tmp_path):
    kind, _, encrypted = request.param.partition(" ")
    inner = LocalObjectStore(tmp_path) if kind == "local" else request.getfixturevalue("s3")
    return EncryptedObjectStore(inner, ring("a"), allow_plain=False) if encrypted else inner


@pytest.mark.parametrize("size", [0, 1, CHUNK - 1, CHUNK, CHUNK + 1, 9 * CHUNK + 5])
def test_every_store_returns_what_was_put(store, size):
    data = os.urandom(size)
    stored = store.put("w/one", io.BytesIO(data))
    assert (stored.size, stored.sha256) == (size, hashlib.sha256(data).hexdigest())
    with store.open("w/one") as handle:
        assert handle.read() == data
        assert handle.seek(0) == 0  # archives are read by seeking
    store.delete("w/one")
    store.delete("w/one")  # deleting twice is fine
    with pytest.raises(FileNotFoundError):
        store.open("w/one")


def test_every_store_lists_and_prunes_one_folder_only(store):
    for key in ("audits/1/a", "audits/1/b", "audits/10/a", "other"):
        store.put(key, io.BytesIO(b"x"))
    assert store.prune("audits/1", 3600) == 0
    assert store.prune("audits/1", -5) == 2  # everything stored before five seconds from now
    assert sorted(store.keys()) == ["audits/10/a", "other"]
    for key in ("../x", "a//b", "A", "/a", ""):
        with pytest.raises(ValueError, match="invalid storage key"):
            store.put(key, io.BytesIO(b"x"))


def test_nothing_readable_reaches_the_disk(tmp_path):
    store = EncryptedObjectStore(LocalObjectStore(tmp_path), ring("a"), allow_plain=False)
    store.put("w/one", io.BytesIO(b"secret source " * 1000))
    store.put("w/two", io.BytesIO(b"secret source " * 1000))
    one, two = (tmp_path / "w" / "one").read_bytes(), (tmp_path / "w" / "two").read_bytes()
    assert b"secret source" not in one and one[-100:] != two[-100:]


def test_an_altered_object_is_refused(tmp_path):
    store = EncryptedObjectStore(LocalObjectStore(tmp_path), ring("a"), allow_plain=False)
    store.put("w/one", io.BytesIO(os.urandom(2 * CHUNK + 10)))
    path = tmp_path / "w" / "one"
    good = path.read_bytes()
    body = len(good) - (2 * CHUNK + 10 + 3 * 16)
    sealed = CHUNK + 16
    first, second = good[body : body + sealed], good[body + sealed : body + 2 * sealed]
    for bad in (
        good[:-1] + bytes([good[-1] ^ 1]),  # one bit
        good[: body + 2 * sealed],  # the last chunk cut off
        good[:body] + second + first + good[body + 2 * sealed :],  # reordered
        good + b"x",
    ):
        path.write_bytes(bad)
        with pytest.raises(DecryptionError):
            store.open("w/one")
    # Another object's file, put in its place, does not pass as this one.
    path.write_bytes(good)
    (tmp_path / "w" / "two").write_bytes(good)
    assert store.open("w/one").read()
    with pytest.raises(DecryptionError):
        store.open("w/two")


def test_objects_from_before_encryption(tmp_path):
    plain, keys = LocalObjectStore(tmp_path), ring("a")
    plain.put("w/old", io.BytesIO(b"PK old upload"))
    assert EncryptedObjectStore(plain, keys, allow_plain=True).open("w/old").read() == (
        b"PK old upload"
    )
    with pytest.raises(DecryptionError, match="not encrypted"):
        EncryptedObjectStore(plain, keys, allow_plain=False).open("w/old")


def test_keys_rotate():
    old, new = new_key(), new_key()
    blob = ring("old", old=old).encrypt(b"value", "user:1")
    both = ring("new", "old", new=new, old=old)
    assert both.decrypt(blob, "user:1") == b"value"
    assert both.key_id(both.encrypt(b"value", "user:1")) == "new"
    with pytest.raises(DecryptionError, match="not configured"):
        ring("new", new=new).decrypt(blob, "user:1")
    with pytest.raises(DecryptionError, match="belongs somewhere else"):
        both.decrypt(blob, "user:2")
    with pytest.raises(DecryptionError):
        both.decrypt(b"plain", "user:1")


KEY = "enp6enp6enp6enp6enp6enp6enp6enp6enp6enp6eno="


@pytest.mark.parametrize("text", ["", "a", "a:c2hvcnQ=", f"a-b:{KEY}", f"a:{KEY},a:{KEY}", "a:!!"])
def test_malformed_keys_are_refused_without_repeating_them(text):
    with pytest.raises(ValueError) as caught:
        KeyRing.parse(text)
    for part in text.replace(",", ":").split(":"):
        assert len(part) < 4 or part not in str(caught.value)


def test_settings_require_keys_in_production_and_never_print_them():
    base = {"environment": "production", "database_url": "postgresql://u:hunter22@x"}
    base |= {"allowed_origins": ["https://a.example"], "mail_driver": "none"}
    with pytest.raises(ValidationError, match="needs encryption_keys"):
        Settings(_env_file=None, **base, encryption_keys=None)
    key = f"a:{new_key()}"
    settings = Settings(_env_file=None, **base, encryption_keys=key)
    assert key not in repr(settings)
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None, **base, encryption_keys=key, storage_driver="s3")
    assert "needs s3_bucket" in str(caught.value)
    assert key not in str(caught.value) and "hunter22" not in str(caught.value)


def test_uploads_are_encrypted_and_an_altered_one_is_a_gap_not_a_crash(user, run_audit, db):
    assert isinstance(get_object_store(), EncryptedObjectStore)
    app_id = user.create_app()["id"]
    data = make_zip({"server.js": b"eval(req.query.x);\n"})
    source = user.upload(app_id, data).json()
    key = db.scalar(select(Source.storage_key).where(Source.id == uuid.UUID(source["id"])))
    path = get_object_store().inner.root / key
    raw = path.read_bytes()
    assert b"server.js" not in raw and b"server.js" in data
    assert db.scalar(select(Source.sha256).where(Source.storage_key == key)) == (
        hashlib.sha256(data).hexdigest()
    )

    path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    audit_id = user.post(f"/applications/{app_id}/audits").json()["id"]
    run_audit(audit_id)
    audit = user.get(f"/audits/{audit_id}").json()
    assert audit["state"] == "complete" and audit["counts"]["findings"] == 0
    assert any("could not be decrypted" in p["message"] for p in audit["progress"])


def test_the_development_key_is_made_once(tmp_path):
    from vibe_audit.dev import development_key

    key = development_key(tmp_path / "data")
    assert len(base64.b64decode(key)) == 32 and development_key(tmp_path / "data") == key
