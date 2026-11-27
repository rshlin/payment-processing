from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.domain.payment import PaymentCreated
from payments.infrastructure.db.outbox import OutboxStore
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
    async with session_factory() as session, session.begin():
        await OutboxStore(session).append(
            (PaymentCreated(new_payment().id), None) for _ in range(3)
        )
    async with session_factory() as session:
        ids = (await session.execute(select(outbox.c.id).order_by(outbox.c.id))).scalars().all()

    relay = OutboxRelay(session_factory, FailingBroker(str(ids[1])), 10, 0)  # type: ignore[arg-type]
    assert await relay.publish_batch() == 2

    async with session_factory() as session:
        rows = (await session.execute(select(outbox.c.id, outbox.c.published_at))).all()
    assert {row.id for row in rows if row.published_at is None} == {ids[1]}
