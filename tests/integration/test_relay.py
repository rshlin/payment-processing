import asyncio
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.infrastructure.db.repository import SqlPaymentRepository
from payments.infrastructure.db.tables import outbox
from payments.infrastructure.messaging.relay import OutboxRelay
from tests.fakes import new_payment


class FailingBroker:
    def __init__(self, failing_id: str) -> None:
        self._failing_id = failing_id

    async def publish(self, *_: Any, message_id: str, **__: Any) -> None:
        if message_id == self._failing_id:
            raise RuntimeError("nack")


async def test_only_confirmed_rows_are_marked_published(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    repository = SqlPaymentRepository(session_factory)
    for key in ("key-1", "key-2", "key-3"):
        await repository.create(new_payment(), idempotency_key=key, request_hash="0" * 64)
    async with session_factory() as session:
        ids = (await session.execute(select(outbox.c.id).order_by(outbox.c.id))).scalars().all()

    relay = OutboxRelay(session_factory, FailingBroker(str(ids[1])), 10, 0)  # type: ignore[arg-type]
    assert await relay.publish_batch() == 2

    async with session_factory() as session:
        rows = (await session.execute(select(outbox.c.id, outbox.c.published_at))).all()
    assert {row.id for row in rows if row.published_at is None} == {ids[1]}


class RecordingBroker:
    def __init__(self) -> None:
        self.published: list[str] = []

    async def publish(self, *_: Any, message_id: str, **__: Any) -> None:
        await asyncio.sleep(0.01)
        self.published.append(message_id)


async def test_parallel_relays_publish_each_row_once(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    repository = SqlPaymentRepository(session_factory)
    for number in range(20):
        key = f"key-{number}"
        await repository.create(new_payment(), idempotency_key=key, request_hash="0" * 64)
    broker = RecordingBroker()

    relays = [OutboxRelay(session_factory, broker, 10, 0) for _ in range(2)]  # type: ignore[arg-type]
    await asyncio.gather(*(relay.publish_batch() for relay in relays))

    async with session_factory() as session:
        rows = (await session.execute(select(outbox.c.id, outbox.c.published_at))).all()
    assert sorted(broker.published) == sorted(str(row.id) for row in rows)
    assert all(row.published_at is not None for row in rows)
