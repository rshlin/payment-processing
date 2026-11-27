from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from payments.domain.errors import InvalidTransitionError
from payments.domain.money import Money


class PaymentStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass
class Payment:
    id: UUID
    money: Money
    description: str
    metadata: dict[str, Any]
    status: PaymentStatus
    webhook_url: str
    created_at: datetime
    processed_at: datetime | None

    @classmethod
    def create(
        cls,
        *,
        money: Money,
        description: str,
        metadata: dict[str, Any],
        webhook_url: str,
        now: datetime,
    ) -> "Payment":
        return cls(
            id=uuid4(),
            money=money,
            description=description,
            metadata=metadata,
            status=PaymentStatus.PENDING,
            webhook_url=webhook_url,
            created_at=now,
            processed_at=None,
        )

    def complete(self, *, succeeded: bool, now: datetime) -> None:
        if self.status is not PaymentStatus.PENDING:
            raise InvalidTransitionError(f"payment {self.id} is already {self.status}")
        self.status = PaymentStatus.SUCCEEDED if succeeded else PaymentStatus.FAILED
        self.processed_at = now
