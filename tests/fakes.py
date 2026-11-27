from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from payments.application.ports import Ordering
from payments.domain import Currency, Money, Payment, PaymentStatus

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def fixed_clock() -> datetime:
    return NOW


def new_payment() -> Payment:
    return Payment.create(
        money=Money(Decimal("100"), Currency.RUB),
        description="order",
        metadata={},
        webhook_url="http://webhook.invalid/hook",
        now=NOW,
    )


def _copy(payment: Payment) -> Payment:
    return replace(payment, metadata=deepcopy(payment.metadata))


class InMemoryPaymentRepository:
    def __init__(self) -> None:
        self.payments: dict[UUID, Payment] = {}
        self.keys: dict[str, tuple[UUID, str]] = {}

    async def create(self, payment: Payment, *, idempotency_key: str, request_hash: str) -> bool:
        if idempotency_key in self.keys:
            return False
        self.payments[payment.id] = _copy(payment)
        self.keys[idempotency_key] = (payment.id, request_hash)
        return True

    async def get(self, payment_id: UUID) -> Payment | None:
        stored = self.payments.get(payment_id)
        return None if stored is None else _copy(stored)

    async def get_by_idempotency_key(self, key: str) -> tuple[Payment, str]:
        payment_id, request_hash = self.keys[key]
        return _copy(self.payments[payment_id]), request_hash

    async def save_outcome(self, payment: Payment) -> bool:
        stored = self.payments[payment.id]
        if stored.status is not PaymentStatus.PENDING:
            return False
        self.payments[payment.id] = replace(
            stored, status=payment.status, processed_at=payment.processed_at
        )
        return True


class FakeGateway:
    def __init__(self, succeed: bool = True) -> None:
        self.succeed = succeed
        self.calls = 0
        self.ordering: Ordering | None = None

    async def charge(self, payment: Payment, ordering: Ordering | None) -> bool:  # noqa: ARG002
        self.calls += 1
        self.ordering = ordering
        return self.succeed


class FakeNotifier:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.sent: list[Payment] = []

    async def notify(self, payment: Payment) -> None:
        if self.error is not None:
            raise self.error
        self.sent.append(payment)
