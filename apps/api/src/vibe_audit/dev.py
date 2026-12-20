"""Development server: embedded PostgreSQL, migrations, then the API with reload.

    python -m vibe_audit.dev

Set VIBE_DATABASE_URL to use another PostgreSQL server instead.
"""

import os
from pathlib import Path

import uvicorn
from alembic import command
from alembic.config import Config

API_ROOT = Path(__file__).resolve().parents[2]


def migrate(url: str) -> None:
    config = Config(API_ROOT / "alembic.ini")
    config.attributes["url"] = url
    command.upgrade(config, "head")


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

    migrate(os.environ["VIBE_DATABASE_URL"])
    try:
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
