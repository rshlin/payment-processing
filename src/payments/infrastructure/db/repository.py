from collections.abc import Callable
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, RowMapping, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from payments.domain import Currency, Money, Payment, PaymentStatus
from payments.infrastructure.db.tables import payments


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


class SqlPaymentRepository:
    def __init__(self, session: AsyncSession, on_change: Callable[[Payment], None]) -> None:
        self._session = session
        self._on_change = on_change

    async def add(self, payment: Payment, *, idempotency_key: str, request_hash: str) -> bool:
        result = await self._session.execute(
            insert(payments)
            .values(_to_row(payment, idempotency_key, request_hash))
            .on_conflict_do_nothing(index_elements=["idempotency_key"])
            .returning(payments.c.id)
        )
        if result.scalar_one_or_none() is None:
            return False
        self._on_change(payment)
        return True

    async def get(self, payment_id: UUID) -> Payment | None:
        row = await self._fetch_row(payments.c.id == payment_id)
        return None if row is None else _to_payment(row)

    async def get_by_idempotency_key(self, key: str) -> tuple[Payment, str] | None:
        row = await self._fetch_row(payments.c.idempotency_key == key)
        return None if row is None else (_to_payment(row), row["request_hash"])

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

    async def _fetch_row(self, condition: ColumnElement[bool]) -> RowMapping | None:
        return (await self._session.execute(select(payments).where(condition))).mappings().first()
