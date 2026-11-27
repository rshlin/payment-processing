from typing import Any
from uuid import UUID

from pydantic import BaseModel

from payments.domain.payment import PaymentCreated

ATTEMPT_HEADER = "x-attempt"


class PaymentMessage(BaseModel):
    payment_id: UUID


def payload(event: PaymentCreated) -> dict[str, Any]:
    return PaymentMessage(payment_id=event.payment_id).model_dump(mode="json")
