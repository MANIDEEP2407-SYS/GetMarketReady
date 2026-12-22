"""The PostgreSQL job queue: exclusive claims, leases, retries."""

import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from vibe_audit.core.database import get_engine
from vibe_audit.jobs.models import Job
from vibe_audit.jobs.queue import Lease, RetryableError, claim, enqueue, fail_exhausted, run_one

EXPIRED = datetime(2000, 1, 1, tzinfo=UTC)


@pytest.fixture
def kind(database):
    """A job kind no other test uses, so tests sharing a database stay apart."""
    return f"test.{uuid.uuid4().hex[:8]}"


def session() -> Session:
    return Session(get_engine(), expire_on_commit=False)


def add(kind, **fields) -> uuid.UUID:
    with session() as db:
        job = enqueue(db, kind, {"n": 1}, **fields)
        db.commit()
        return job.id


def load(job_id) -> Job:
    with session() as db:
        return db.get(Job, job_id)


def test_a_job_is_claimed_once(kind):
    job_id = add(kind)
    with session() as a, session() as b:
        assert claim(a, 60, [kind], "a").id == job_id
        assert claim(b, 60, [kind], "b") is None
    job = load(job_id)
    assert (job.state, job.attempts, job.locked_by) == ("running", 1, "a")


def test_concurrent_claims_never_share_a_job(kind):
    ids = {add(kind) for _ in range(6)}
    claimed: list = []

    def worker(name):
        with session() as db:
            while job := claim(db, 60, [kind], name):
                claimed.append(job.id)

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(claimed) == sorted(ids)


def test_a_lapsed_lease_is_claimed_again(kind):
    job_id = add(kind)
    with session() as db:
        claim(db, 60, [kind], "dead")
        db.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(locked_until=datetime.now(UTC) - timedelta(1))
        )
        db.commit()
        job = claim(db, 60, [kind], "alive")
    assert (job.id, job.attempts, job.locked_by) == (job_id, 2, "alive")


def test_exhausted_jobs_with_lapsed_leases_fail(kind):
    job_id = add(kind, max_attempts=1)
    with session() as db:
        claim(db, 60, [kind], "dead")
        db.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(locked_until=datetime.now(UTC) - timedelta(1))
        )
        db.commit()
        assert claim(db, 60, [kind]) is None
        assert fail_exhausted(db) >= 1
    assert load(job_id).state == "failed"


def test_success_retry_and_failure(kind):
    outcomes = iter(["ok", "retry", "boom"])
    seen = []

    def handler(db, job):
        seen.append(job.id)
        outcome = next(outcomes)
        if outcome == "retry":
            raise RetryableError("timeout")
        if outcome == "boom":
            raise ValueError("bad input")

    ids = [add(kind) for _ in range(3)]
    for _ in ids:
        assert run_one(session, {kind: handler}, 60)
    assert not run_one(session, {kind: handler}, 60)  # the retry waits for its backoff
    done, retried, failed = (load(i) for i in seen)
    assert done.state == "done" and done.finished_at
    assert retried.state == "queued" and retried.run_after > datetime.now(UTC)
    assert retried.last_error == "timeout"
    assert failed.state == "failed" and "ValueError" in failed.last_error


def test_retries_stop_at_the_limit(kind):
    job_id = add(kind, max_attempts=2)

    def handler(db, job):
        raise RetryableError("still down")

    for _ in range(2):
        with session() as db:
            db.execute(update(Job).where(Job.id == job_id).values(run_after=datetime.now(UTC)))
            db.commit()
        run_one(session, {kind: handler}, 60)
    job = load(job_id)
    assert (job.state, job.attempts) == ("failed", 2)


def test_other_kinds_are_left_alone(kind):
    other = add(kind + ".other")
    assert not run_one(session, {kind: lambda db, job: None}, 60)
    assert load(other).state == "queued"


def test_lease_is_renewed_while_working(kind):
    job_id = add(kind)
    with session() as db:
        claim(db, 1, [kind])
    before = load(job_id).locked_until
    with Lease(session, job_id, 1):
        time.sleep(0.8)
    assert load(job_id).locked_until > before
