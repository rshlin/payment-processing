import asyncio
import logging

from faststream.rabbit import RabbitBroker
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.infrastructure.db.outbox import OutboxStore
from payments.infrastructure.messaging.messages import ATTEMPT_HEADER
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
            store = OutboxStore(session)
            rows = await store.claim_batch(self._batch_size)
            results = await asyncio.gather(
                *(
                    self._broker.publish(
                        row.payload,
                        exchange=EXCHANGE,
                        routing_key=ROUTES[row.event_type],
                        headers={ATTEMPT_HEADER: 1},
                        message_id=str(row.id),
                        persist=True,
                    )
                    for row in rows
                ),
                return_exceptions=True,
            )
            confirmed = []
            for row, result in zip(rows, results, strict=True):
                if isinstance(result, BaseException):
                    logger.error("outbox row %s not published", row.id, exc_info=result)
                else:
                    confirmed.append(row.id)
            if confirmed:
                await store.mark_published(confirmed)
        return len(confirmed)

    async def run(self) -> None:
        while True:
            try:
                published = await self.publish_batch()
            except Exception:
                logger.exception("outbox relay batch failed")
                published = 0
            if not published:
                await asyncio.sleep(self._poll_interval)
