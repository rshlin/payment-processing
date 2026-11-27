from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from payments.infrastructure.config import Settings


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(Settings().database_url)
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE payments, outbox, ordering_sequences"))
    yield async_sessionmaker(engine)
    await engine.dispose()
