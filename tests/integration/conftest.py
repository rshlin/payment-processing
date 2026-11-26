import os
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.infrastructure.db.engine import make_session_factory
from payments.infrastructure.db.tables import metadata


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    factory = make_session_factory(os.environ["DATABASE_URL"])
    engine = factory.kw["bind"]
    async with engine.begin() as connection:
        await connection.run_sync(metadata.create_all)
        await connection.execute(text("TRUNCATE payments, outbox"))
    yield factory
    await engine.dispose()
