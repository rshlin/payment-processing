import asyncio
import os
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql import Select

from payments.application.use_cases import CreatePayment, CreatePaymentCommand
from payments.domain import Currency, Money, Payment
from payments.infrastructure.db.tables import outbox, payments
from payments.infrastructure.db.uow import SqlUnitOfWork
from tests.fakes import fixed_clock

if "DATABASE_URL" not in os.environ:
    pytest.skip("DATABASE_URL is not set", allow_module_level=True)

COMMAND = CreatePaymentCommand(
    idempotency_key="key-1",
    amount=Decimal("100.00"),
    currency=Currency.USD,
    description="order 42",
    metadata={"order": 42},
    webhook_url="https://example.com/hook",
)


def new_payment() -> Payment:
    return Payment.create(
        money=Money(COMMAND.amount, COMMAND.currency),
        description=COMMAND.description,
        metadata=COMMAND.metadata,
        idempotency_key=COMMAND.idempotency_key,
        request_hash="0" * 64,
        webhook_url=COMMAND.webhook_url,
        now=fixed_clock(),
    )


async def count(session_factory: async_sessionmaker[AsyncSession], query: Select[int]) -> int:
    async with session_factory() as session:
        return (await session.execute(query)).scalar_one()


async def test_commit_writes_payment_and_outbox_atomically(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    payment = new_payment()
    async with SqlUnitOfWork(session_factory) as unit:
        assert await unit.payments.add(payment)
        await unit.commit()

    async with session_factory() as session:
        rows = (await session.execute(select(outbox))).all()
    assert [(row.event_type, row.aggregate_id) for row in rows] == [("payment.created", payment.id)]
    async with SqlUnitOfWork(session_factory) as unit:
        assert await unit.payments.get(payment.id) == payment


async def test_exit_without_commit_writes_nothing(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async def add_then_fail() -> None:
        async with SqlUnitOfWork(session_factory) as unit:
            await unit.payments.add(new_payment())
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await add_then_fail()

    assert await count(session_factory, select(func.count()).select_from(payments)) == 0
    assert await count(session_factory, select(func.count()).select_from(outbox)) == 0


async def test_concurrent_same_key_creates_one_payment(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    create = CreatePayment(lambda: SqlUnitOfWork(session_factory), fixed_clock)

    first, second = await asyncio.gather(create(COMMAND), create(COMMAND))

    assert first.id == second.id
    assert await count(session_factory, select(func.count()).select_from(payments)) == 1
    assert await count(session_factory, select(func.count()).select_from(outbox)) == 1


async def test_save_outcome_only_once(session_factory: async_sessionmaker[AsyncSession]) -> None:
    payment = new_payment()
    async with SqlUnitOfWork(session_factory) as unit:
        await unit.payments.add(payment)
        await unit.commit()
    payment.complete(succeeded=True, now=fixed_clock())

    results = []
    for _ in range(2):
        async with SqlUnitOfWork(session_factory) as unit:
            saved = await unit.payments.save_outcome(payment)
            if saved:
                await unit.commit()
        results.append(saved)

    assert results == [True, False]
