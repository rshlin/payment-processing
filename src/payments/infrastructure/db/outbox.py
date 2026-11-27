from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy import Row, delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from payments.infrastructure.db.tables import outbox

PAYMENT_CREATED = "payment.created"
CLEANUP_LOCK_KEY = 7_250_001


class OutboxStore:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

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

    async def delete_published_older_than(self, retention: timedelta) -> int | None:
        acquired = await self._session.scalar(
            text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": CLEANUP_LOCK_KEY}
        )
        if not acquired:
            return None
        result = await self._session.execute(
            delete(outbox)
            .where(outbox.c.published_at < func.now() - retention)
            .returning(outbox.c.id)
        )
        return len(result.all())
