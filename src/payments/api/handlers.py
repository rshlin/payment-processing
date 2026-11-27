import math
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi.exceptions import RequestValidationError

from payments.api.generated.models import CreatePaymentRequest, PaymentAccepted, PaymentDetails
from payments.application.use_cases import CreatePayment, CreatePaymentCommand, GetPayment
from payments.domain import Currency


def _unstorable(value: Any) -> str | None:
    if isinstance(value, str):
        return "NUL character" if "\x00" in value else None
    if isinstance(value, float):
        return None if math.isfinite(value) else "non-finite number"
    if isinstance(value, dict):
        return next((e for item in (*value, *value.values()) if (e := _unstorable(item))), None)
    if isinstance(value, list):
        return next((e for item in value if (e := _unstorable(item))), None)
    return None


@dataclass(frozen=True)
class PaymentHandlers:
    create: CreatePayment
    get: GetPayment

    async def create_payment(
        self, idempotency_key: str, body: CreatePaymentRequest
    ) -> PaymentAccepted:
        if problem := _unstorable(body.metadata):
            raise RequestValidationError(
                [{"type": "value_error", "loc": ("body", "metadata"), "msg": problem}]
            )
        payment = await self.create(
            CreatePaymentCommand(
                idempotency_key=idempotency_key,
                amount=body.amount,
                currency=Currency(body.currency),
                description=body.description,
                metadata=body.metadata,
                webhook_url=body.webhook_url,
            )
        )
        return PaymentAccepted(
            payment_id=payment.id, status=payment.status, created_at=payment.created_at
        )

    async def get_payment(self, payment_id: UUID) -> PaymentDetails:
        payment = await self.get(payment_id)
        return PaymentDetails(
            payment_id=payment.id,
            amount=str(payment.money.amount),
            currency=payment.money.currency,
            description=payment.description,
            metadata=payment.metadata,
            status=payment.status,
            webhook_url=payment.webhook_url,
            created_at=payment.created_at,
            processed_at=payment.processed_at,
        )
