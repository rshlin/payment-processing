from types import TracebackType
from typing import TYPE_CHECKING, Self

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.infrastructure.db.outbox import OutboxStore
from payments.infrastructure.db.repository import SqlPaymentRepository

if TYPE_CHECKING:
    from payments.domain import Payment


class SqlUnitOfWork:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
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
        events = (event for payment in self._touched for event in payment.pull_events())
        await self._outbox.append(events)
        await self._session.commit()
