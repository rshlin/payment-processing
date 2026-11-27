import asyncio
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.application.use_cases import CreatePayment, CreatePaymentCommand
from payments.domain import Currency
from payments.infrastructure.db.tables import ordering_sequences, outbox
from payments.infrastructure.db.uow import SqlUnitOfWork
from tests.fakes import fixed_clock, new_payment


def command(key: str) -> CreatePaymentCommand:
    return CreatePaymentCommand(
        idempotency_key=key,
        amount=Decimal("100.00"),
        currency=Currency.USD,
        description="order",
        metadata={"account_id": "acc-1"},
        webhook_url="https://example.com/hook",
    )


def create_use_case(
    session_factory: async_sessionmaker[AsyncSession], pointer: str | None = "/account_id"
) -> CreatePayment:
    return CreatePayment(
        lambda: SqlUnitOfWork(session_factory, ordering_key_pointer=pointer), fixed_clock
    )


async def payloads(session_factory: async_sessionmaker[AsyncSession]) -> list[dict[str, Any]]:
    async with session_factory() as session:
        result = await session.execute(select(outbox.c.payload).order_by(outbox.c.id))
        return [row.payload for row in result]


async def seqs(session_factory: async_sessionmaker[AsyncSession]) -> list[int]:
    return [item["ordering"]["seq"] for item in await payloads(session_factory)]


async def test_concurrent_creates_get_gapless_seq(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    create = create_use_case(session_factory)

    await asyncio.gather(*(create(command(f"key-{i}")) for i in range(10)))

    assert sorted(await seqs(session_factory)) == list(range(1, 11))


async def test_replay_does_not_consume_seq(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    create = create_use_case(session_factory)

    await create(command("key-1"))
    await create(command("key-1"))
    await asyncio.gather(create(command("key-1")), create(command("key-1")))
    await create(command("key-2"))

    assert await seqs(session_factory) == [1, 2]


async def test_rollback_leaves_no_gap(session_factory: async_sessionmaker[AsyncSession]) -> None:
    try:
        async with SqlUnitOfWork(session_factory, ordering_key_pointer="/account_id") as unit:
            await unit.payments.add(new_payment(), idempotency_key="lost", request_hash="0" * 64)
            raise RuntimeError("boom")
    except RuntimeError:
        pass

    await create_use_case(session_factory)(command("key-1"))

    assert await seqs(session_factory) == [1]


async def test_feature_off_skips_counter(session_factory: async_sessionmaker[AsyncSession]) -> None:
    await create_use_case(session_factory, pointer=None)(command("key-1"))

    assert "ordering" not in (await payloads(session_factory))[0]
    async with session_factory() as session:
        count = await session.scalar(select(func.count()).select_from(ordering_sequences))
    assert count == 0
