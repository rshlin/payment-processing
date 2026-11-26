import logging
from uuid import UUID

from faststream import AckPolicy
from faststream.rabbit import RabbitBroker, RabbitMessage
from pydantic import BaseModel

from payments.application.use_cases import ProcessPayment
from payments.infrastructure.messaging.topology import (
    EXCHANGE,
    NEW_QUEUE,
    PAYMENTS_EXCHANGE,
    next_route,
)

logger = logging.getLogger(__name__)


class PaymentMessage(BaseModel):
    payment_id: UUID


def register_consumer(broker: RabbitBroker, process: ProcessPayment, max_attempts: int) -> None:
    @broker.subscriber(NEW_QUEUE, PAYMENTS_EXCHANGE, ack_policy=AckPolicy.REJECT_ON_ERROR)
    async def handle(body: PaymentMessage, message: RabbitMessage) -> None:
        attempt = int(message.headers.get("x-attempt", 1))
        try:
            await process(body.payment_id)
        except Exception:
            logger.exception("payment %s failed on attempt %d", body.payment_id, attempt)
            await broker.publish(
                body.model_dump(mode="json"),
                exchange=EXCHANGE,
                routing_key=next_route(attempt, max_attempts),
                headers={"x-attempt": attempt + 1},
                persist=True,
            )
