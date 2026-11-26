from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from payments.api.generated.models import CreatePaymentRequest, PaymentAccepted, PaymentDetails
from payments.application.use_cases import CreatePayment, CreatePaymentCommand, GetPayment
from payments.domain import Currency


@dataclass(frozen=True)
class PaymentHandlers:
    create: CreatePayment
    get: GetPayment

    async def create_payment(
        self, idempotency_key: str, body: CreatePaymentRequest
    ) -> PaymentAccepted:
        payment = await self.create(
            CreatePaymentCommand(
                idempotency_key=idempotency_key,
                amount=Decimal(body.amount),
                currency=Currency(body.currency),
                description=body.description,
                metadata=body.metadata,
                webhook_url=str(body.webhook_url),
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
