from typing import Any
from uuid import UUID

from sqlalchemy import (
    CTE,
    ColumnElement,
    Insert,
    RowMapping,
    Select,
    func,
    literal,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.engine import MappingResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.domain import Currency, Money, Payment, PaymentStatus
from payments.infrastructure.db.ordering import ordering_key
from payments.infrastructure.db.tables import ordering_sequences, outbox, payments
from payments.infrastructure.messaging.messages import payload

PAYMENT_CREATED = "payment.created"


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


def _upsert_seq(key: str, payment_row: CTE) -> CTE:
    statement = insert(ordering_sequences).from_select(
        ["key", "last_seq"], select(literal(key), literal(1)).select_from(payment_row)
    )
    return (
        statement.on_conflict_do_update(
            index_elements=["key"], set_={"last_seq": ordering_sequences.c.last_seq + 1}
        )
        .returning(ordering_sequences.c.last_seq)
        .cte("s")
    )


def _insert_outbox(payment: Payment, payment_row: CTE, key: str | None) -> Insert:
    message: ColumnElement[Any] = literal(payload(payment.id), JSONB)
    source: Select[Any] = select(payment_row.c.id, literal(PAYMENT_CREATED))
    if key is not None:
        seq = _upsert_seq(key, payment_row)
        ordering = func.jsonb_build_object("key", key, "seq", seq.c.last_seq)
        message = message.op("||")(func.jsonb_build_object("ordering", ordering))
        source = source.join_from(payment_row, seq, true())
    return insert(outbox).from_select(
        ["aggregate_id", "event_type", "payload"], source.add_columns(message)
    )


class SqlPaymentRepository:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        ordering_key_pointer: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._ordering_key_pointer = ordering_key_pointer

    async def create(self, payment: Payment, *, idempotency_key: str, request_hash: str) -> bool:
        payment_row = _insert_payment(payment, idempotency_key, request_hash)
        statement = _insert_outbox(payment, payment_row, self._ordering_key(payment))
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

    def _ordering_key(self, payment: Payment) -> str | None:
        if self._ordering_key_pointer is None:
            return None
        return ordering_key(payment.metadata, self._ordering_key_pointer)

    async def _select(self, condition: ColumnElement[bool]) -> MappingResult:
        async with self._session_factory() as session:
            result = await session.execute(select(payments).where(condition))
            return result.mappings()
