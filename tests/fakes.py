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
        webhook_url="https://example.com/hook",
        now=NOW,
    )


def _snapshot(payment: Payment) -> Payment:
    return replace(payment, metadata=deepcopy(payment.metadata), _events=[])


Keys = dict[str, tuple[UUID, str]]


class InMemoryPaymentRepository:
    def __init__(
        self,
        committed: dict[UUID, Payment],
        staged: dict[UUID, Payment],
        touched: list[Payment],
        committed_keys: Keys,
        staged_keys: Keys,
    ) -> None:
        self._committed = committed
        self._staged = staged
        self._touched = touched
        self._committed_keys = committed_keys
        self._staged_keys = staged_keys

    def _visible(self) -> dict[UUID, Payment]:
        return self._committed | self._staged

    async def add(self, payment: Payment, *, idempotency_key: str, request_hash: str) -> bool:
        if idempotency_key in self._committed_keys | self._staged_keys:
            return False
        self._staged[payment.id] = _snapshot(payment)
        self._staged_keys[idempotency_key] = (payment.id, request_hash)
        self._touched.append(payment)
        return True

    async def get(self, payment_id: UUID) -> Payment | None:
        stored = self._visible().get(payment_id)
        return None if stored is None else _snapshot(stored)

    async def get_by_idempotency_key(self, key: str) -> tuple[Payment, str] | None:
        found = (self._committed_keys | self._staged_keys).get(key)
        if found is None:
            return None
        payment_id, request_hash = found
        return _snapshot(self._visible()[payment_id]), request_hash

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
    def __init__(
        self, payments: dict[UUID, Payment], outbox: list[PaymentCreated], keys: Keys
    ) -> None:
        self._committed = payments
        self._outbox = outbox
        self._keys = keys
        self._staged: dict[UUID, Payment] = {}
        self._staged_keys: Keys = {}
        self._touched: list[Payment] = []
        self.payments = InMemoryPaymentRepository(
            payments, self._staged, self._touched, keys, self._staged_keys
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self._discard()

    async def commit(self) -> None:
        self._committed.update(self._staged)
        self._keys.update(self._staged_keys)
        self._outbox.extend(event for p in self._touched for event in p.pull_events())
        self._discard()

    def _discard(self) -> None:
        self._staged.clear()
        self._staged_keys.clear()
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
