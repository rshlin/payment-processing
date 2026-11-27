from uuid import UUID

from pydantic import BaseModel

ATTEMPT_HEADER = "x-attempt"
LAST_ERROR_HEADER = "x-last-error"
LAST_ERROR_LIMIT = 200


class PaymentMessage(BaseModel):
    payment_id: UUID
