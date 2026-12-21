"""Development server: embedded PostgreSQL, migrations, a background worker, then the API.

    python -m vibe_audit.dev

The API and the worker both restart when a file under src changes. Set VIBE_DATABASE_URL to use
another PostgreSQL server instead.
"""

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

import uvicorn
import watchfiles
from alembic import command
from alembic.config import Config

from vibe_audit.core.crypto import new_key

API_ROOT = Path(__file__).resolve().parents[2]


def migrate(url: str) -> None:
    config = Config(API_ROOT / "alembic.ini")
    config.attributes["url"] = url
    command.upgrade(config, "head")


def development_key(folder: Path) -> str:
    """One key for this machine's development data, made on first use."""
    folder.mkdir(exist_ok=True)
    path = folder / "encryption.key"
    try:
        with path.open("x", encoding="ascii") as out:
            out.write(new_key())
    except FileExistsError:
        pass
    return path.read_text(encoding="ascii").strip()


log = logging.getLogger("vibe_audit.dev")


class Worker:
    """Keeps one worker process running and restarts it when the source changes.

    The worker gets its own process group: on Windows the API's reloader sends Ctrl+C to the whole
    console group, which would otherwise stop the worker every time a file is saved.
    """

    def __init__(self) -> None:
        self.stop = threading.Event()
        self.process: subprocess.Popen | None = None
        self.lock = threading.Lock()

    def start(self) -> None:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        with self.lock:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "vibe_audit.jobs.worker"], creationflags=flags
            )

    def end(self) -> None:
        with self.lock:
            process, self.process = self.process, None
        if process is None:
            return
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()

    def supervise(self) -> None:
        changes = watchfiles.watch(
            API_ROOT / "src", stop_event=self.stop, rust_timeout=1000, yield_on_timeout=True
        )
        for changed in changes:
            if self.stop.is_set():
                break
            if changed:
                log.info("source changed; restarting the worker")
                self.end()
                self.start()
            elif self.process is not None and self.process.poll() is not None:
                log.warning("worker exited with %s; restarting it", self.process.returncode)
                self.start()

    def __enter__(self) -> "Worker":
        self.start()
        threading.Thread(target=self.supervise, daemon=True).start()
        return self

    def __exit__(self, *_) -> None:
        self.stop.set()
        self.end()


def main() -> None:
    server = None
    if "VIBE_DATABASE_URL" not in os.environ:
        import pixeltable_pgserver

        data = API_ROOT / ".data"
        data.mkdir(exist_ok=True)
        server = pixeltable_pgserver.get_server(data / "postgres", cleanup_mode="stop")
        os.environ["VIBE_DATABASE_URL"] = server.get_uri()
    # Browser tests create many accounts from one address.
    os.environ.setdefault("VIBE_REGISTRATIONS_MAX_PER_IP", "1000")
    os.environ.setdefault("VIBE_STORAGE_ROOT", str(API_ROOT / ".data" / "objects"))

    os.environ.setdefault("VIBE_MAIL_DRIVER", "folder")
    os.environ.setdefault("VIBE_MAIL_FOLDER", str(API_ROOT / ".data" / "mail"))
    if "VIBE_ENCRYPTION_KEYS" not in os.environ:
        os.environ["VIBE_ENCRYPTION_KEYS"] = "dev:" + development_key(API_ROOT / ".data")

    migrate(os.environ["VIBE_DATABASE_URL"])
    try:
        with Worker():
            uvicorn.run(
                "vibe_audit.main:create_app",
                factory=True,
                host="127.0.0.1",
                port=int(os.environ.get("VIBE_API_PORT", "8000")),
                reload=True,
                reload_dirs=[str(API_ROOT / "src")],
            )
    finally:
        if server:
            server.cleanup()


if __name__ == "__main__":
    main()
