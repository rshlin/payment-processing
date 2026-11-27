from typing import Any
from uuid import UUID

from pydantic import BaseModel

from payments.application.ports import Ordering
from payments.domain.payment import PaymentCreated

ATTEMPT_HEADER = "x-attempt"


class PaymentMessage(BaseModel):
    payment_id: UUID
    ordering: Ordering | None = None


def payload(event: PaymentCreated, ordering: Ordering | None) -> dict[str, Any]:
    message = PaymentMessage(payment_id=event.payment_id, ordering=ordering)
    return message.model_dump(mode="json", exclude_none=True)
