import logging
from http import HTTPStatus

import httpx
from faststream import AckPolicy
from faststream.rabbit import RabbitBroker, RabbitMessage
from sqlalchemy.exc import DBAPIError

from payments.application.errors import PaymentNotFoundError
from payments.application.use_cases import ProcessPayment
from payments.infrastructure.messaging.messages import (
    ATTEMPT_HEADER,
    LAST_ERROR_HEADER,
    LAST_ERROR_LIMIT,
    PaymentMessage,
)
from payments.infrastructure.messaging.topology import (
    DLQ,
    EXCHANGE,
    NEW_QUEUE,
    PAYMENTS_EXCHANGE,
    next_route,
)

logger = logging.getLogger(__name__)

_RETRYABLE_CLIENT_ERRORS = {HTTPStatus.REQUEST_TIMEOUT, HTTPStatus.TOO_MANY_REQUESTS}


def _is_permanent(exc: Exception) -> bool:
    if isinstance(exc, PaymentNotFoundError | httpx.InvalidURL | httpx.UnsupportedProtocol):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        response = exc.response
        return response.is_client_error and response.status_code not in _RETRYABLE_CLIENT_ERRORS
    return False


def _is_infrastructure(exc: Exception) -> bool:
    return isinstance(exc, OSError) or (isinstance(exc, DBAPIError) and exc.connection_invalidated)


def register_subscriber(broker: RabbitBroker, process: ProcessPayment, max_attempts: int) -> None:
    @broker.subscriber(NEW_QUEUE, PAYMENTS_EXCHANGE, ack_policy=AckPolicy.REJECT_ON_ERROR)
    async def handle(body: PaymentMessage, message: RabbitMessage) -> None:
        attempt = int(message.headers.get(ATTEMPT_HEADER, 1))
        try:
            await process(body.payment_id, body.ordering)
        except Exception as exc:
            infrastructure = _is_infrastructure(exc) and max_attempts > 1
            if infrastructure:
                logger.warning(
                    "payment %s attempt %d hit infrastructure error, retrying: %s: %s",
                    body.payment_id,
                    attempt,
                    type(exc).__name__,
                    exc,
                )
            else:
                logger.exception("payment %s failed on attempt %d", body.payment_id, attempt)
            routed = min(attempt, max_attempts - 1) if infrastructure else attempt
            route = DLQ if _is_permanent(exc) else next_route(routed, max_attempts)
            await broker.publish(
                body.model_dump(mode="json", exclude_none=True),
                exchange=EXCHANGE,
                routing_key=route,
                headers={
                    ATTEMPT_HEADER: attempt if infrastructure or route == DLQ else attempt + 1,
                    LAST_ERROR_HEADER: f"{type(exc).__name__}: {exc}"[:LAST_ERROR_LIMIT],
                },
                message_id=message.message_id,
                persist=True,
            )
