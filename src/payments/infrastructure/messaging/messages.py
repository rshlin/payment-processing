from typing import Any
from uuid import UUID

from pydantic import BaseModel

from payments.application.ports import Ordering

ATTEMPT_HEADER = "x-attempt"


class PaymentMessage(BaseModel):
    payment_id: UUID
    ordering: Ordering | None = None


def payload(payment_id: UUID) -> dict[str, Any]:
    return PaymentMessage(payment_id=payment_id).model_dump(mode="json", exclude_none=True)
