from uuid import UUID

from pydantic import BaseModel

from payments.application.ports import Ordering

ATTEMPT_HEADER = "x-attempt"


class PaymentMessage(BaseModel):
    payment_id: UUID
    ordering: Ordering | None = None
