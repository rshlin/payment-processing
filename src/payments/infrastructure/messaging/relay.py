import asyncio
import contextlib
import logging

from faststream.rabbit import RabbitBroker
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.infrastructure.db.outbox import OutboxStore
from payments.infrastructure.messaging.topology import EXCHANGE, NEW

logger = logging.getLogger(__name__)


class OutboxRelay:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        broker: RabbitBroker,
        batch_size: int,
        poll_interval: float,
        publish_timeout: float,
    ) -> None:
        self._session_factory = session_factory
        self._broker = broker
        self._batch_size = batch_size
        self._poll_interval = poll_interval
        self._publish_timeout = publish_timeout

    async def publish_batch(self) -> int:
        async with self._session_factory() as session, session.begin():
            store = OutboxStore(session)
            rows = await store.claim_batch(self._batch_size)
            results = await asyncio.gather(
                *(
                    self._broker.publish(
                        row.payload,
                        exchange=EXCHANGE,
                        routing_key=NEW,
                        message_id=str(row.id),
                        persist=True,
                        message_type=row.event_type,
                        timeout=self._publish_timeout,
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

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                published = await self.publish_batch()
            except Exception:
                logger.exception("outbox relay batch failed")
                published = 0
            if not published:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), self._poll_interval)
