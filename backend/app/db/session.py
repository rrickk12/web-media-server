"""Database engine and session helpers."""

from collections.abc import AsyncGenerator
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession
from sqlalchemy.exc import OperationalError
import asyncio

from app.core.config import get_settings


def _prepare_sqlite(database_url: str) -> dict[str, Any]:
    """Return sqlite-specific engine kwargs and ensure the DB path exists."""

    if not database_url.startswith("sqlite"):
        return {}

    connect_args: dict[str, Any] = {
        # Allow asyncio threads and give more time before "database is locked" errors.
        "check_same_thread": False,
        "timeout": 30,
    }

    try:
        url = make_url(database_url)
        db_path = url.database or ""
        if db_path and db_path != ":memory:":
            Path(db_path).expanduser().resolve(strict=False).parent.mkdir(parents=True, exist_ok=True)
    except Exception:
        # Path resolution issues should not block startup; engine creation will surface real errors.
        return connect_args

    return connect_args


def _configure_sqlite_pragmas(engine: AsyncEngine, database_url: str) -> None:
    """Enable WAL and foreign keys to reduce lock contention and enforce integrity."""

    if not database_url.startswith("sqlite"):
        return

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record) -> None:  # type: ignore[override]
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("PRAGMA foreign_keys=ON;")
        except Exception:
            # Best-effort; if a pragma fails we still continue with defaults.
            pass
        finally:
            cursor.close()


@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine:
    """Return a cached async engine based on current settings."""

    settings = get_settings()
    connect_args = _prepare_sqlite(settings.database_url)
    engine = create_async_engine(
        settings.database_url,
        echo=settings.debug,
        future=True,
        connect_args=connect_args or None,
        pool_pre_ping=True,
        pool_size=max(settings.database_pool_size, 1),
        max_overflow=max(settings.database_max_overflow, 0),
        pool_timeout=max(settings.database_pool_timeout, 1),
    )
    _configure_sqlite_pragmas(engine, settings.database_url)
    return engine


@lru_cache(maxsize=1)
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return a cached async session factory."""

    return async_sessionmaker(
        bind=get_engine(),
        class_=AsyncSession,
        expire_on_commit=False,
    )


async def init_db() -> None:
    """Create database tables in dev environments (Alembic preferred)."""

    async with get_engine().begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency that yields a database session."""

    async with get_session_factory()() as session:
        yield session


async def commit_with_retry(
    session: AsyncSession,
    *,
    attempts: int = 5,
    base_delay: float = 0.1,
) -> None:
    """Commit with retry on sqlite lock errors."""

    for attempt in range(attempts):
        try:
            await session.commit()
            return
        except OperationalError as exc:
            await session.rollback()
            message = str(exc).lower()
            if "database is locked" not in message or attempt >= attempts - 1:
                raise
            await asyncio.sleep(base_delay * (attempt + 1))
