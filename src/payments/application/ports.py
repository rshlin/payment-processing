from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from payments.domain import Payment


@dataclass(frozen=True)
class Ordering:
    key: str
    seq: int


class PaymentRepository(Protocol):
    async def create(
        self, payment: Payment, *, idempotency_key: str, request_hash: str
    ) -> bool: ...

    async def get(self, payment_id: UUID) -> Payment | None: ...

    async def get_by_idempotency_key(self, key: str) -> tuple[Payment, str]: ...

    async def save_outcome(self, payment: Payment) -> bool: ...


Clock = Callable[[], datetime]


class PaymentGateway(Protocol):
    async def charge(self, payment: Payment, ordering: Ordering | None) -> bool: ...


class WebhookNotifier(Protocol):
    async def notify(self, payment: Payment) -> None: ...
