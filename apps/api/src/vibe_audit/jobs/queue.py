"""A PostgreSQL job queue (ADR 0004).

Workers claim with FOR UPDATE SKIP LOCKED, so two workers never take the same job, and hold a
lease they renew while working. A job whose lease lapses (the worker died) is claimed again.
All times come from the database clock, so workers on hosts with skewed clocks still agree.
"""

import logging
import os
import socket
import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from vibe_audit.jobs.models import Job

log = logging.getLogger(__name__)

WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"


class RetryableError(Exception):
    """An infrastructure failure worth another attempt, such as a network timeout."""


Handler = Callable[[Session, Job], None]


def enqueue(db: Session, kind: str, payload: dict[str, Any], *, max_attempts: int = 3) -> Job:
    """Add a job to the caller's transaction, so it exists only if the caller commits."""
    job = Job(kind=kind, payload=payload, max_attempts=max_attempts)
    db.add(job)
    return job


def claim(db: Session, lease_seconds: int, kinds: list[str], worker: str = WORKER_ID) -> Job | None:
    """Take the next due job of one of the given kinds, or reclaim one whose lease lapsed."""
    now = func.statement_timestamp()
    candidate = (
        select(Job.id)
        .where(
            or_(
                (Job.state == "queued") & (Job.run_after <= now),
                (Job.state == "running") & (Job.locked_until < now),
            ),
            Job.attempts < Job.max_attempts,
            Job.kind.in_(kinds),
        )
        .order_by(Job.run_after, Job.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    job = db.scalar(
        update(Job)
        .where(Job.id == candidate)
        .values(
            state="running",
            attempts=Job.attempts + 1,
            locked_by=worker,
            locked_until=now + timedelta(seconds=lease_seconds),
        )
        .returning(Job)
    )
    db.commit()
    return job


def fail_exhausted(db: Session) -> int:
    """Jobs whose lease lapsed on their last attempt will never be claimed again."""
    result = db.execute(
        update(Job)
        .where(
            Job.state == "running",
            Job.locked_until < func.statement_timestamp(),
            Job.attempts >= Job.max_attempts,
        )
        .values(
            state="failed",
            last_error="worker stopped responding",
            finished_at=func.statement_timestamp(),
        )
    )
    db.commit()
    return result.rowcount


class Lease:
    """Renews a job's lease in the background while its handler runs."""

    def __init__(self, session_factory: Callable[[], Session], job_id: UUID, seconds: int):
        self._factory, self._job_id, self._seconds = session_factory, job_id, seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self) -> "Lease":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()

    def _run(self) -> None:
        while not self._stop.wait(self._seconds / 3):
            try:
                with self._factory() as db:
                    db.execute(
                        update(Job)
                        .where(Job.id == self._job_id, Job.state == "running")
                        .values(
                            locked_until=func.statement_timestamp()
                            + timedelta(seconds=self._seconds)
                        )
                    )
                    db.commit()
            except Exception:  # keep trying; the lease only lapses if renewals keep failing
                log.exception("lease renewal failed")


def run_one(
    session_factory: Callable[[], Session],
    handlers: dict[str, Handler],
    lease_seconds: int,
    worker: str = WORKER_ID,
) -> bool:
    """Claim and run one job. Returns False when there was nothing to do."""
    with session_factory() as db:
        fail_exhausted(db)
        job = claim(db, lease_seconds, list(handlers), worker)
        if not job:
            return False
        job_id = job.id
        handler = handlers[job.kind]
        try:
            with Lease(session_factory, job_id, lease_seconds):
                handler(db, job)
            db.commit()
            outcome: dict[str, Any] = {"state": "done", "last_error": None}
        except RetryableError as exc:
            db.rollback()
            delay = timedelta(seconds=30 * 2 ** (job.attempts - 1))
            retry = job.attempts < job.max_attempts
            outcome = {
                "state": "queued" if retry else "failed",
                "run_after": func.statement_timestamp() + delay,
                "last_error": str(exc)[:2000],
            }
        except Exception as exc:
            db.rollback()
            log.exception("job %s failed", job_id)
            outcome = {"state": "failed", "last_error": f"{type(exc).__name__}: {exc}"[:2000]}
        if outcome["state"] != "queued":
            outcome["finished_at"] = func.statement_timestamp()
        db.execute(
            update(Job)
            .where(Job.id == job_id, Job.locked_by == worker)
            .values(locked_by=None, locked_until=None, **outcome)
        )
        db.commit()
        return True
