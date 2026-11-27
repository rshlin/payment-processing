from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import Row, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from payments.application.ports import Ordering
from payments.domain.payment import PaymentCreated
from payments.infrastructure.db.tables import outbox
from payments.infrastructure.messaging.messages import payload


class OutboxStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append(self, items: Iterable[tuple[PaymentCreated, Ordering | None]]) -> None:
        rows = [
            {
                "aggregate_id": event.payment_id,
                "event_type": event.type,
                "payload": payload(event, ordering),
            }
            for event, ordering in items
        ]
        if rows:
            await self._session.execute(insert(outbox), rows)

    async def claim_batch(self, limit: int) -> Sequence[Row[int, str, dict[str, Any]]]:
        result = await self._session.execute(
            select(outbox.c.id, outbox.c.event_type, outbox.c.payload)
            .where(outbox.c.published_at.is_(None))
            .order_by(outbox.c.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return result.all()

    async def mark_published(self, ids: Sequence[int]) -> None:
        await self._session.execute(
            update(outbox).where(outbox.c.id.in_(ids)).values(published_at=func.now())
        )
