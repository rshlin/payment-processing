import asyncio
import contextlib
import logging
import time
from datetime import timedelta

from faststream.rabbit import RabbitBroker
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.infrastructure.db.outbox import OutboxStore
from payments.infrastructure.messaging.topology import EXCHANGE, NEW

logger = logging.getLogger(__name__)

CLEANUP_INTERVAL = 3600


class OutboxRelay:
    def __init__(  # noqa: PLR0913, PLR0917
        self,
        session_factory: async_sessionmaker[AsyncSession],
        broker: RabbitBroker,
        batch_size: int,
        poll_interval: float,
        publish_timeout: float,
        retention: timedelta,
    ) -> None:
        self._session_factory = session_factory
        self._broker = broker
        self._batch_size = batch_size
        self._poll_interval = poll_interval
        self._publish_timeout = publish_timeout
        self._retention = retention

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
            failures = []
            for row, result in zip(rows, results, strict=True):
                if isinstance(result, BaseException):
                    failures.append(result)
                else:
                    confirmed.append(row.id)
            if failures:
                logger.error("%d outbox rows not published", len(failures), exc_info=failures[0])
            if confirmed:
                await store.mark_published(confirmed)
        return len(confirmed)

    async def cleanup(self) -> None:
        async with self._session_factory() as session, session.begin():
            deleted = await OutboxStore(session).delete_published_older_than(self._retention)
        if deleted:
            logger.info("outbox cleanup deleted %d rows", deleted)

    async def run(self, stop: asyncio.Event) -> None:
        last_cleanup: float | None = None
        while not stop.is_set():
            if last_cleanup is None or time.monotonic() - last_cleanup >= CLEANUP_INTERVAL:
                last_cleanup = time.monotonic()
                try:
                    await self.cleanup()
                except Exception:
                    logger.exception("outbox cleanup failed")
            try:
                published = await self.publish_batch()
            except Exception:
                logger.exception("outbox relay batch failed")
                published = 0
            if not published:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), self._poll_interval)
