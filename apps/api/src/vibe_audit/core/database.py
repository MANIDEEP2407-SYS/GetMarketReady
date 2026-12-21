import asyncio
from collections.abc import AsyncIterator
from functools import lru_cache
from weakref import WeakKeyDictionary

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import Engine, MetaData, create_engine
from sqlalchemy.orm import DeclarativeBase, Session

from vibe_audit.core.settings import get_settings


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def normalise_url(url: str) -> str:
    """Select the psycopg 3 driver for plain postgresql:// URLs."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        normalise_url(settings.database_url),
        pool_pre_ping=True,
        pool_size=settings.database_pool_size,
        max_overflow=0,
    )


_places: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = WeakKeyDictionary()


async def get_db() -> AsyncIterator[Session]:
    """One session per request. Services commit explicitly; anything else rolls back.

    A request waits here, without occupying a thread, until a connection is free for it. It keeps
    that connection between steps, and each step needs a thread: if requests waited for a
    connection inside a thread instead, they could take every thread and those that already have
    a connection could never finish.
    """
    loop = asyncio.get_running_loop()
    places = _places.setdefault(loop, asyncio.Semaphore(get_settings().database_pool_size))
    async with places:
        session = Session(get_engine(), expire_on_commit=False)
        try:
            yield session
        finally:
            await run_in_threadpool(session.close)
