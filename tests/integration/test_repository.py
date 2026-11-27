import asyncio
from decimal import Decimal
from typing import Any

from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.application.use_cases import CreatePayment, CreatePaymentCommand
from payments.domain import Currency
from payments.infrastructure.db.repository import SqlPaymentRepository
from payments.infrastructure.db.tables import outbox, payments
from tests.fakes import fixed_clock, new_payment

COMMAND = CreatePaymentCommand(
    idempotency_key="key-1",
    amount=Decimal("100.00"),
    currency=Currency.USD,
    description="order 42",
    metadata={"order": 42},
    webhook_url="http://webhook.invalid/hook",
)

IDEMPOTENCY = {"idempotency_key": "key-1", "request_hash": "0" * 64}


async def test_create_writes_payment_and_outbox_row_in_one_statement(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    repository = SqlPaymentRepository(session_factory)
    payment = new_payment()
    statements: list[str] = []
    engine = session_factory.kw["bind"].sync_engine

    def record(*args: Any) -> None:
        statements.append(args[2])

    event.listen(engine, "before_cursor_execute", record)
    created = await repository.create(payment, **IDEMPOTENCY)
    event.remove(engine, "before_cursor_execute", record)

    assert created
    assert len(statements) == 1
    async with session_factory() as session:
        rows = (await session.execute(select(outbox))).all()
    assert [(r.aggregate_id, r.event_type, r.payload) for r in rows] == [
        (payment.id, "payment.created", {"payment_id": str(payment.id)})
    ]
    assert await repository.get(payment.id) == payment


async def test_concurrent_same_key_creates_one_payment(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    create = CreatePayment(SqlPaymentRepository(session_factory), fixed_clock)

    first, second = await asyncio.gather(create(COMMAND), create(COMMAND))

    assert first.id == second.id
    async with session_factory() as session:
        assert await session.scalar(select(func.count()).select_from(payments)) == 1
        assert await session.scalar(select(func.count()).select_from(outbox)) == 1


async def test_save_outcome_only_once(session_factory: async_sessionmaker[AsyncSession]) -> None:
    repository = SqlPaymentRepository(session_factory)
    payment = new_payment()
    await repository.create(payment, **IDEMPOTENCY)
    payment.complete(succeeded=True, now=fixed_clock())

    assert [await repository.save_outcome(payment) for _ in range(2)] == [True, False]
