import asyncio
import logging

from faststream.rabbit import RabbitBroker
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.infrastructure.db.tables import outbox
from payments.infrastructure.messaging.topology import EXCHANGE, ROUTES

logger = logging.getLogger(__name__)


class OutboxRelay:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        broker: RabbitBroker,
        batch_size: int,
        poll_interval: float,
    ) -> None:
        self._session_factory = session_factory
        self._broker = broker
        self._batch_size = batch_size
        self._poll_interval = poll_interval

    async def publish_batch(self) -> int:
        async with self._session_factory() as session, session.begin():
            rows = (
                await session.execute(
                    select(outbox.c.id, outbox.c.event_type, outbox.c.payload)
                    .where(outbox.c.published_at.is_(None))
                    .order_by(outbox.c.id)
                    .limit(self._batch_size)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for row in rows:
                await self._broker.publish(
                    row.payload,
                    exchange=EXCHANGE,
                    routing_key=ROUTES[row.event_type],
                    headers={"x-attempt": 1},
                    message_id=str(row.id),
                    persist=True,
                )
            if rows:
                await session.execute(
                    update(outbox)
                    .where(outbox.c.id.in_([row.id for row in rows]))
                    .values(published_at=func.now())
                )
        return len(rows)

    async def run(self) -> None:
        while True:
            try:
                published = await self.publish_batch()
            except Exception:
                logger.exception("outbox relay batch failed")
                published = 0
            if not published:
                await asyncio.sleep(self._poll_interval)
