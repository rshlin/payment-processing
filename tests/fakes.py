from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Self
from uuid import UUID

from payments.application.ports import Ordering
from payments.domain import Currency, Money, Payment, PaymentCreated, PaymentStatus

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=UTC)


def fixed_clock() -> datetime:
    return NOW


def new_payment() -> Payment:
    return Payment.create(
        money=Money(Decimal("100"), Currency.RUB),
        description="order",
        metadata={},
        webhook_url="https://example.com/hook",
        now=NOW,
    )


def _snapshot(payment: Payment) -> Payment:
    return replace(payment, metadata=deepcopy(payment.metadata), _events=[])


@dataclass
class InMemoryStore:
    payments: dict[UUID, Payment] = field(default_factory=dict)
    keys: dict[str, tuple[UUID, str]] = field(default_factory=dict)
    outbox: list[PaymentCreated] = field(default_factory=list)


class InMemoryPaymentRepository:
    def __init__(
        self, committed: InMemoryStore, staged: InMemoryStore, touched: list[Payment]
    ) -> None:
        self._committed = committed
        self._staged = staged
        self._touched = touched

    def _payments(self) -> dict[UUID, Payment]:
        return self._committed.payments | self._staged.payments

    async def add(self, payment: Payment, *, idempotency_key: str, request_hash: str) -> bool:
        if idempotency_key in self._committed.keys | self._staged.keys:
            return False
        self._staged.payments[payment.id] = _snapshot(payment)
        self._staged.keys[idempotency_key] = (payment.id, request_hash)
        self._touched.append(payment)
        return True

    async def get(self, payment_id: UUID) -> Payment | None:
        stored = self._payments().get(payment_id)
        return None if stored is None else _snapshot(stored)

    async def get_by_idempotency_key(self, key: str) -> tuple[Payment, str] | None:
        found = (self._committed.keys | self._staged.keys).get(key)
        if found is None:
            return None
        payment_id, request_hash = found
        return _snapshot(self._payments()[payment_id]), request_hash

    async def save_outcome(self, payment: Payment) -> bool:
        stored = self._payments().get(payment.id)
        if stored is None or stored.status is not PaymentStatus.PENDING:
            return False
        self._staged.payments[payment.id] = replace(
            stored, status=payment.status, processed_at=payment.processed_at
        )
        self._touched.append(payment)
        return True


class InMemoryUnitOfWork:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store
        self._staged = InMemoryStore()
        self._touched: list[Payment] = []
        self.payments = InMemoryPaymentRepository(store, self._staged, self._touched)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self._discard()

    async def commit(self) -> None:
        self._store.payments.update(self._staged.payments)
        self._store.keys.update(self._staged.keys)
        self._store.outbox.extend(event for p in self._touched for event in p.pull_events())
        self._discard()

    def _discard(self) -> None:
        self._staged.payments.clear()
        self._staged.keys.clear()
        self._touched.clear()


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
