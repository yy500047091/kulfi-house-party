import os
from collections.abc import AsyncGenerator

import asyncpg
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.deps import get_redis
from app.db.base import Base
from app.db.session import get_db_session
from app.main import app
from app.services.redis_manager import RedisManager

ADMIN_PG_DSN = os.getenv(
    "TEST_ADMIN_PG_DSN",
    "postgresql://kulfi:kulfi_dev_password@postgres:5432/kulfi_party",
)
TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://kulfi:kulfi_dev_password@postgres:5432/kulfi_party_test",
)
TEST_REDIS_URL = os.getenv("TEST_REDIS_URL", "redis://redis:6379/1")


async def _ensure_test_database() -> None:
    """Create the isolated kulfi_party_test database if it does not already exist."""
    conn = await asyncpg.connect(ADMIN_PG_DSN)
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = 'kulfi_party_test'"
        )
        if not exists:
            await conn.execute("CREATE DATABASE kulfi_party_test")
    finally:
        await conn.close()


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    await _ensure_test_database()
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    async with session_factory() as session:
        await session.execute(
            text(
                "TRUNCATE TABLE couple_question_history, party_decks, couple_history_archives, couples, users "
                "RESTART IDENTITY CASCADE"
            )
        )
        await session.commit()
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def test_redis() -> AsyncGenerator[RedisManager, None]:
    manager = RedisManager(redis_url=TEST_REDIS_URL, default_ttl_seconds=600)
    await manager.connect()
    await manager.client.flushdb()
    try:
        yield manager
    finally:
        await manager.client.flushdb()
        await manager.close()


@pytest_asyncio.fixture
async def client(
    db_session: AsyncSession,
    test_redis: RedisManager,
) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    def override_get_redis() -> RedisManager:
        return test_redis

    app.dependency_overrides[get_db_session] = override_get_db
    app.dependency_overrides[get_redis] = override_get_redis
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as async_client:
        yield async_client
    app.dependency_overrides.clear()
