import logging

from faststream import AckPolicy
from faststream.rabbit import RabbitBroker, RabbitMessage

from payments.application.use_cases import ProcessPayment
from payments.infrastructure.messaging.messages import (
    ATTEMPT_HEADER,
    LAST_ERROR_HEADER,
    LAST_ERROR_LIMIT,
    PaymentMessage,
)
from payments.infrastructure.messaging.topology import (
    EXCHANGE,
    NEW_QUEUE,
    PAYMENTS_EXCHANGE,
    next_route,
)

logger = logging.getLogger(__name__)


def register_subscriber(broker: RabbitBroker, process: ProcessPayment, max_attempts: int) -> None:
    @broker.subscriber(NEW_QUEUE, PAYMENTS_EXCHANGE, ack_policy=AckPolicy.REJECT_ON_ERROR)
    async def handle(body: PaymentMessage, message: RabbitMessage) -> None:
        attempt = int(message.headers.get(ATTEMPT_HEADER, 1))
        try:
            await process(body.payment_id, body.ordering)
        except Exception as exc:
            logger.exception("payment %s failed on attempt %d", body.payment_id, attempt)
            await broker.publish(
                body.model_dump(mode="json", exclude_none=True),
                exchange=EXCHANGE,
                routing_key=next_route(attempt, max_attempts),
                headers={
                    ATTEMPT_HEADER: attempt + 1,
                    LAST_ERROR_HEADER: f"{type(exc).__name__}: {exc}"[:LAST_ERROR_LIMIT],
                },
                message_id=message.message_id,
                persist=True,
            )
