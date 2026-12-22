"""Background worker: python -m vibe_audit.jobs.worker

Runs jobs one at a time. Start more processes for more throughput; the queue keeps them apart.
"""

import logging
import signal
import threading

from sqlalchemy.orm import Session

from vibe_audit.audits import pipeline
from vibe_audit.builder import runner
from vibe_audit.core import registry  # noqa: F401  (loads every model)
from vibe_audit.core.database import get_engine
from vibe_audit.core.settings import get_settings
from vibe_audit.jobs.queue import Handler, run_one

log = logging.getLogger("vibe_audit.worker")

HANDLERS: dict[str, Handler] = {
    pipeline.JOB_KIND: pipeline.run_job,
    runner.JOB_KIND: runner.run_job,
}


def session() -> Session:
    return Session(get_engine())


def work(stop: threading.Event) -> None:
    settings = get_settings()
    log.info("worker started")
    while not stop.is_set():
        try:
            with session() as db:
                pipeline.fail_orphaned(db)
                runner.fail_orphaned(db)
            busy = run_one(session, HANDLERS, settings.job_lease_seconds)
        except Exception:
            log.exception("worker loop error")
            busy = False
        if not busy:
            stop.wait(settings.worker_poll_seconds)
    log.info("worker stopped")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    work(stop)


if __name__ == "__main__":
    main()
