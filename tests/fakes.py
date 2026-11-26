from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Self
from uuid import UUID

from payments.domain import Currency, Money, Payment, PaymentCreated, PaymentStatus

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def fixed_clock() -> datetime:
    return NOW


def new_payment() -> Payment:
    return Payment.create(
        money=Money(Decimal("100"), Currency.RUB),
        description="order",
        metadata={},
        idempotency_key="key",
        request_hash="0" * 64,
        webhook_url="https://example.com/hook",
        now=NOW,
    )


def _snapshot(payment: Payment) -> Payment:
    return replace(payment, metadata=deepcopy(payment.metadata), _events=[])


class InMemoryPaymentRepository:
    def __init__(
        self,
        committed: dict[UUID, Payment],
        staged: dict[UUID, Payment],
        touched: list[Payment],
    ) -> None:
        self._committed = committed
        self._staged = staged
        self._touched = touched

    def _visible(self) -> dict[UUID, Payment]:
        return self._committed | self._staged

    async def add(self, payment: Payment) -> bool:
        if await self.get_by_idempotency_key(payment.idempotency_key) is not None:
            return False
        self._staged[payment.id] = _snapshot(payment)
        self._touched.append(payment)
        return True

    async def get(self, payment_id: UUID) -> Payment | None:
        stored = self._visible().get(payment_id)
        return None if stored is None else _snapshot(stored)

    async def get_by_idempotency_key(self, key: str) -> Payment | None:
        return next(
            (_snapshot(p) for p in self._visible().values() if p.idempotency_key == key), None
        )

    async def save_outcome(self, payment: Payment) -> bool:
        stored = self._visible().get(payment.id)
        if stored is None or stored.status is not PaymentStatus.PENDING:
            return False
        self._staged[payment.id] = replace(
            stored, status=payment.status, processed_at=payment.processed_at
        )
        self._touched.append(payment)
        return True


class InMemoryUnitOfWork:
    def __init__(self, payments: dict[UUID, Payment], outbox: list[PaymentCreated]) -> None:
        self._committed = payments
        self._outbox = outbox
        self._staged: dict[UUID, Payment] = {}
        self._touched: list[Payment] = []
        self.payments = InMemoryPaymentRepository(payments, self._staged, self._touched)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self._staged.clear()
        self._touched.clear()

    async def commit(self) -> None:
        self._committed.update(self._staged)
        self._outbox.extend(event for p in self._touched for event in p.pull_events())
        self._staged.clear()
        self._touched.clear()


class FakeGateway:
    def __init__(self, succeed: bool = True) -> None:
        self.succeed = succeed
        self.calls = 0

    async def charge(self, payment: Payment) -> bool:  # noqa: ARG002
        self.calls += 1
        return self.succeed


class FakeNotifier:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.sent: list[Payment] = []

    async def notify(self, payment: Payment) -> None:
        if self.error is not None:
            raise self.error
        self.sent.append(payment)
