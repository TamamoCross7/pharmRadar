import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.config import settings
from src.database import create_engine_and_session_factory, get_db
from src.main import app


@pytest.fixture
async def session_factory(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Provision an isolated SQLite database migrated via Alembic."""
    db_path = tmp_path / "test_pharm.db"
    db_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"

    original_url = settings.DATABASE_URL
    settings.DATABASE_URL = db_url
    try:
        alembic_cfg = Config("alembic.ini")
        alembic_cfg.set_main_option("sqlalchemy.url", db_url)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")
    finally:
        settings.DATABASE_URL = original_url

    test_engine, factory = create_engine_and_session_factory(db_url)
    try:
        yield factory
    finally:
        await test_engine.dispose()


@pytest.fixture
async def db_session(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with session_factory() as session:
        yield session


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """Provide an HTTPX AsyncClient wired to the FastAPI ASGI app."""

    async def _override_get_db() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as async_client:
            yield async_client
    finally:
        app.dependency_overrides.clear()
