from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest

from payments.application.errors import IdempotencyConflictError, PaymentNotFoundError
from payments.application.ports import Ordering
from payments.application.use_cases import (
    CreatePayment,
    CreatePaymentCommand,
    GetPayment,
    ProcessPayment,
)
from payments.domain import Currency, PaymentStatus
from tests.fakes import NOW, FakeGateway, FakeNotifier, InMemoryPaymentRepository, fixed_clock

COMMAND = CreatePaymentCommand(
    idempotency_key="key-1",
    amount=Decimal("100.00"),
    currency=Currency.RUB,
    description="order",
    metadata={"a": 1, "b": 2},
    webhook_url="https://example.com/hook",
)


@pytest.fixture
def store() -> InMemoryPaymentRepository:
    return InMemoryPaymentRepository()


@pytest.fixture
def create(store: InMemoryPaymentRepository) -> CreatePayment:
    return CreatePayment(store, fixed_clock)


async def test_create_stores_payment(
    create: CreatePayment, store: InMemoryPaymentRepository
) -> None:
    payment = await create(COMMAND)

    assert store.payments == {payment.id: payment}


async def test_replay_returns_same_payment_without_creating(
    create: CreatePayment, store: InMemoryPaymentRepository
) -> None:
    first = await create(COMMAND)
    second = await create(COMMAND)

    assert second.id == first.id
    assert len(store.payments) == 1


async def test_equivalent_body_is_replay(create: CreatePayment) -> None:
    first = await create(replace(COMMAND, amount=Decimal("100"), metadata={"a": 1, "b": 2}))
    second = await create(replace(COMMAND, amount=Decimal("100.00"), metadata={"b": 2, "a": 1}))

    assert second.id == first.id


async def test_same_key_different_body_conflicts(create: CreatePayment) -> None:
    await create(COMMAND)

    with pytest.raises(IdempotencyConflictError):
        await create(replace(COMMAND, description="other"))


async def test_get_unknown_raises_not_found(store: InMemoryPaymentRepository) -> None:
    with pytest.raises(PaymentNotFoundError):
        await GetPayment(store)(uuid4())


@pytest.mark.parametrize(
    ("succeed", "expected"),
    [(True, PaymentStatus.SUCCEEDED), (False, PaymentStatus.FAILED)],
)
async def test_process_pending_charges_saves_and_notifies(
    succeed: bool, expected: PaymentStatus, create: CreatePayment, store: InMemoryPaymentRepository
) -> None:
    notifier = FakeNotifier()
    payment = await create(COMMAND)

    await ProcessPayment(store, FakeGateway(succeed), notifier, fixed_clock)(payment.id, None)

    assert store.payments[payment.id].status is expected
    assert store.payments[payment.id].processed_at == NOW
    assert notifier.sent[-1].status is expected


async def test_process_passes_ordering_to_gateway(
    create: CreatePayment, store: InMemoryPaymentRepository
) -> None:
    gateway = FakeGateway()
    payment = await create(COMMAND)

    await ProcessPayment(store, gateway, FakeNotifier(), fixed_clock)(
        payment.id, Ordering("acc-1", 3)
    )

    assert gateway.ordering == Ordering("acc-1", 3)


async def test_process_final_payment_skips_gateway_and_renotifies(
    create: CreatePayment, store: InMemoryPaymentRepository
) -> None:
    gateway = FakeGateway()
    notifier = FakeNotifier()
    process = ProcessPayment(store, gateway, notifier, fixed_clock)
    payment = await create(COMMAND)

    await process(payment.id, None)
    await process(payment.id, None)

    assert gateway.calls == 1
    assert len(notifier.sent) == 2


async def test_notify_failure_propagates_after_status_saved(
    create: CreatePayment, store: InMemoryPaymentRepository
) -> None:
    notifier = FakeNotifier(error=ConnectionError("webhook down"))
    payment = await create(COMMAND)

    with pytest.raises(ConnectionError):
        await ProcessPayment(store, FakeGateway(), notifier, fixed_clock)(payment.id, None)

    assert store.payments[payment.id].status is PaymentStatus.SUCCEEDED
