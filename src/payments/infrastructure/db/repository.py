from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, RowMapping, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from payments.domain import Currency, Money, Payment, PaymentStatus
from payments.infrastructure.db.tables import payments


def _to_row(payment: Payment) -> dict[str, Any]:
    return {
        "id": payment.id,
        "amount": payment.money.amount,
        "currency": payment.money.currency.value,
        "description": payment.description,
        "metadata": payment.metadata,
        "status": payment.status.value,
        "idempotency_key": payment.idempotency_key,
        "request_hash": payment.request_hash,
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
        idempotency_key=row["idempotency_key"],
        request_hash=row["request_hash"],
        webhook_url=row["webhook_url"],
        created_at=row["created_at"],
        processed_at=row["processed_at"],
    )


class SqlPaymentRepository:
    def __init__(self, session: AsyncSession, on_change: Callable[[Payment], None]) -> None:
        self._session = session
        self._on_change = on_change

    async def add(self, payment: Payment) -> bool:
        result = await self._session.execute(
            insert(payments)
            .values(_to_row(payment))
            .on_conflict_do_nothing(index_elements=["idempotency_key"])
            .returning(payments.c.id)
        )
        if result.scalar_one_or_none() is None:
            return False
        self._on_change(payment)
        return True

    async def get(self, payment_id: UUID) -> Payment | None:
        return await self._fetch(payments.c.id == payment_id)

    async def get_by_idempotency_key(self, key: str) -> Payment | None:
        return await self._fetch(payments.c.idempotency_key == key)

    async def save_outcome(self, payment: Payment) -> bool:
        result = await self._session.execute(
            update(payments)
            .where(payments.c.id == payment.id, payments.c.status == PaymentStatus.PENDING.value)
            .values(status=payment.status.value, processed_at=payment.processed_at)
            .returning(payments.c.id)
        )
        if result.scalar_one_or_none() is None:
            return False
        self._on_change(payment)
        return True

    async def _fetch(self, condition: ColumnElement[bool]) -> Payment | None:
        row = (await self._session.execute(select(payments).where(condition))).mappings().first()
        return None if row is None else _to_payment(row)
