from types import TracebackType
from typing import Self

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.application.ports import Ordering
from payments.domain import Payment
from payments.infrastructure.db.ordering import next_seq, ordering_key
from payments.infrastructure.db.outbox import OutboxStore
from payments.infrastructure.db.repository import SqlPaymentRepository


class SqlUnitOfWork:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        ordering_key_pointer: str | None = None,
    ) -> None:
        self._ordering_key_pointer = ordering_key_pointer
        self._session = session_factory()
        self._touched: list[Payment] = []
        self.payments = SqlPaymentRepository(self._session, self._touched.append)
        self._outbox = OutboxStore(self._session)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self._session.close()

    async def commit(self) -> None:
        items = [
            (event, await self._ordering(payment))
            for payment in self._touched
            for event in payment.pull_events()
        ]
        await self._outbox.append(items)
        await self._session.commit()

    async def _ordering(self, payment: Payment) -> Ordering | None:
        if self._ordering_key_pointer is None:
            return None
        key = ordering_key(payment.metadata, self._ordering_key_pointer)
        return None if key is None else Ordering(key, await next_seq(self._session, key))
