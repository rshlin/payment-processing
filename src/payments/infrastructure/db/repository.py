from typing import Any
from uuid import UUID

from sqlalchemy import (
    CTE,
    ColumnElement,
    Insert,
    RowMapping,
    literal,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.engine import MappingResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.domain import Currency, Money, Payment, PaymentStatus
from payments.infrastructure.db.outbox import PAYMENT_CREATED
from payments.infrastructure.db.tables import outbox, payments


def _to_row(payment: Payment, idempotency_key: str, request_hash: str) -> dict[str, Any]:
    return {
        "id": payment.id,
        "amount": payment.money.amount,
        "currency": payment.money.currency.value,
        "description": payment.description,
        "metadata": payment.metadata,
        "status": payment.status.value,
        "idempotency_key": idempotency_key,
        "request_hash": request_hash,
        "webhook_url": payment.webhook_url,
        "created_at": payment.created_at,
        "processed_at": payment.processed_at,
    }


def _to_payment(row: RowMapping) -> Payment:
    return Payment(
        id=row["id"],
        money=Money(row["amount"], Currency(row["currency"])),
        description=row["description"],
        metadata=row["metadata"],
        status=PaymentStatus(row["status"]),
        webhook_url=row["webhook_url"],
        created_at=row["created_at"],
        processed_at=row["processed_at"],
    )


def _insert_payment(payment: Payment, idempotency_key: str, request_hash: str) -> CTE:
    return (
        insert(payments)
        .values(_to_row(payment, idempotency_key, request_hash))
        .on_conflict_do_nothing(index_elements=["idempotency_key"])
        .returning(payments.c.id)
        .cte("p")
    )


def _insert_outbox(payment: Payment, payment_row: CTE) -> Insert:
    message = literal({"payment_id": str(payment.id)}, JSONB)
    return insert(outbox).from_select(
        ["aggregate_id", "event_type", "payload"],
        select(payment_row.c.id, literal(PAYMENT_CREATED), message),
    )


class SqlPaymentRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def create(self, payment: Payment, *, idempotency_key: str, request_hash: str) -> bool:
        payment_row = _insert_payment(payment, idempotency_key, request_hash)
        statement = _insert_outbox(payment, payment_row)
        async with self._session_factory() as session, session.begin():
            result = await session.execute(statement.returning(outbox.c.id))
            return result.first() is not None

    async def get(self, payment_id: UUID) -> Payment | None:
        row = (await self._select(payments.c.id == payment_id)).first()
        return None if row is None else _to_payment(row)

    async def get_by_idempotency_key(self, key: str) -> tuple[Payment, str]:
        row = (await self._select(payments.c.idempotency_key == key)).one()
        return _to_payment(row), row["request_hash"]

    async def save_outcome(self, payment: Payment) -> bool:
        statement = (
            update(payments)
            .where(payments.c.id == payment.id, payments.c.status == PaymentStatus.PENDING.value)
            .values(status=payment.status.value, processed_at=payment.processed_at)
            .returning(payments.c.id)
        )
        async with self._session_factory() as session, session.begin():
            return (await session.execute(statement)).first() is not None

    async def _select(self, condition: ColumnElement[bool]) -> MappingResult:
        async with self._session_factory() as session:
            result = await session.execute(select(payments).where(condition))
            return result.mappings()
