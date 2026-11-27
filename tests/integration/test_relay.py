import asyncio
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.infrastructure.config import Settings
from payments.infrastructure.db.repository import SqlPaymentRepository
from payments.infrastructure.db.tables import outbox
from payments.infrastructure.messaging.broker import make_broker
from payments.infrastructure.messaging.relay import OutboxRelay
from payments.infrastructure.messaging.topology import PAYMENTS_EXCHANGE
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

    relay = OutboxRelay(session_factory, FailingBroker(str(ids[1])), 10, 0, 5)  # type: ignore[arg-type]
    assert await relay.publish_batch() == 2

    async with session_factory() as session:
        rows = (await session.execute(select(outbox.c.id, outbox.c.published_at))).all()
    assert {row.id for row in rows if row.published_at is None} == {ids[1]}


class BarrierBroker:
    def __init__(self, expected: int) -> None:
        self.published: list[str] = []
        self._expected = expected
        self._all_claimed = asyncio.Event()

    async def publish(self, *_: Any, message_id: str, **__: Any) -> None:
        self.published.append(message_id)
        if len(self.published) >= self._expected:
            self._all_claimed.set()
        await self._all_claimed.wait()


async def test_parallel_relays_publish_each_row_once(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    repository = SqlPaymentRepository(session_factory)
    for number in range(20):
        key = f"key-{number}"
        await repository.create(new_payment(), idempotency_key=key, request_hash="0" * 64)
    broker = BarrierBroker(20)

    relays = [OutboxRelay(session_factory, broker, 10, 0, 5) for _ in range(2)]  # type: ignore[arg-type]
    await asyncio.wait_for(asyncio.gather(*(relay.publish_batch() for relay in relays)), 5)

    async with session_factory() as session:
        rows = (await session.execute(select(outbox.c.id, outbox.c.published_at))).all()
    assert sorted(broker.published) == sorted(str(row.id) for row in rows)
    assert all(row.published_at is not None for row in rows)


async def test_unroutable_row_stays_unpublished(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    repository = SqlPaymentRepository(session_factory)
    await repository.create(new_payment(), idempotency_key="key-1", request_hash="0" * 64)
    broker = make_broker(Settings().rabbitmq_url)
    async with broker:
        exchange = await broker.declare_exchange(PAYMENTS_EXCHANGE)
        relay = OutboxRelay(session_factory, broker, 10, 0, 5)
        try:
            assert await relay.publish_batch() == 0
        finally:
            await exchange.delete()

    async with session_factory() as session:
        published_at = (await session.execute(select(outbox.c.published_at))).scalar_one()
    assert published_at is None
