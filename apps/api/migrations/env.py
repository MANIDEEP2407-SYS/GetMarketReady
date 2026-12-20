from alembic import context
from sqlalchemy import create_engine

from vibe_audit.core.database import normalise_url
from vibe_audit.core.registry import metadata

url = context.config.attributes.get("url")
if url is None:
    from vibe_audit.core.settings import get_settings

    url = get_settings().database_url

if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported.")

with create_engine(normalise_url(url)).connect() as connection:
    context.configure(connection=connection, target_metadata=metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
