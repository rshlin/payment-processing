from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar
from uuid import UUID, uuid4

from payments.domain.errors import InvalidTransition
from payments.domain.money import Money


class PaymentStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True)
class PaymentCreated:
    type: ClassVar[str] = "payment.created"

    payment_id: UUID


@dataclass
class Payment:
    id: UUID
    money: Money
    description: str
    metadata: dict[str, Any]
    status: PaymentStatus
    idempotency_key: str
    request_hash: str
    webhook_url: str
    created_at: datetime
    processed_at: datetime | None
    _events: list[PaymentCreated] = field(default_factory=list, repr=False, compare=False)

    @classmethod
    def create(  # noqa: PLR0913
        cls,
        *,
        money: Money,
        description: str,
        metadata: dict[str, Any],
        idempotency_key: str,
        request_hash: str,
        webhook_url: str,
        now: datetime,
    ) -> "Payment":
        payment = cls(
            id=uuid4(),
            money=money,
            description=description,
            metadata=metadata,
            status=PaymentStatus.PENDING,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            webhook_url=webhook_url,
            created_at=now,
            processed_at=None,
        )
        payment._events.append(PaymentCreated(payment.id))
        return payment

    def complete(self, *, succeeded: bool, now: datetime) -> None:
        if self.status is not PaymentStatus.PENDING:
            raise InvalidTransition(f"payment {self.id} is already {self.status}")
        self.status = PaymentStatus.SUCCEEDED if succeeded else PaymentStatus.FAILED
        self.processed_at = now

    def pull_events(self) -> list[PaymentCreated]:
        events, self._events = self._events, []
        return events
