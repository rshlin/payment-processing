from datetime import UTC, datetime
from decimal import Decimal

import pytest

from payments.domain import (
    Currency,
    InvalidAmount,
    InvalidTransition,
    Money,
    Payment,
    PaymentCreated,
    PaymentStatus,
)

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def new_payment() -> Payment:
    return Payment.create(
        money=Money(Decimal("100"), Currency.RUB),
        description="order",
        metadata={},
        idempotency_key="key",
        request_hash="hash",
        webhook_url="https://example.com/hook",
        now=NOW,
    )


def test_money_quantizes_to_cents() -> None:
    assert Money(Decimal("100"), Currency.RUB).amount == Decimal("100.00")


@pytest.mark.parametrize("amount", [Decimal("0"), Decimal("-1"), Decimal("1.001")])
def test_money_rejects_invalid_amounts(amount: Decimal) -> None:
    with pytest.raises(InvalidAmount):
        Money(amount, Currency.USD)


def test_create_is_pending_and_records_event() -> None:
    payment = new_payment()

    assert payment.status is PaymentStatus.PENDING
    assert payment.processed_at is None
    assert payment.pull_events() == [PaymentCreated(payment.id)]
    assert payment.pull_events() == []


@pytest.mark.parametrize(
    ("succeeded", "status"),
    [(True, PaymentStatus.SUCCEEDED), (False, PaymentStatus.FAILED)],
)
def test_complete_sets_outcome(succeeded: bool, status: PaymentStatus) -> None:
    payment = new_payment()

    payment.complete(succeeded=succeeded, now=NOW)

    assert payment.status is status
    assert payment.processed_at == NOW


def test_complete_twice_is_invalid() -> None:
    payment = new_payment()
    payment.complete(succeeded=True, now=NOW)

    with pytest.raises(InvalidTransition):
        payment.complete(succeeded=False, now=NOW)
