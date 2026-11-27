from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from aio_pika.abc import FieldValue
from faststream.rabbit import RabbitBroker, RabbitMessage, TestRabbitBroker
from sqlalchemy.exc import DBAPIError

from payments.infrastructure.messaging.messages import ATTEMPT_HEADER, LAST_ERROR_HEADER
from payments.infrastructure.messaging.subscriber import register_subscriber
from payments.infrastructure.messaging.topology import (
    DLQ,
    EXCHANGE,
    NEW,
    PAYMENTS_EXCHANGE,
    retry_queue,
)

MAX_ATTEMPTS = 3


class Harness:
    def __init__(self, broker: RabbitBroker, process: AsyncMock) -> None:
        self.broker = broker
        self.process = process
        self.republished: list[tuple[str, RabbitMessage]] = []

    async def deliver(self, payment_id: str, headers: dict[str, FieldValue]) -> None:
        await self.broker.publish(
            {"payment_id": payment_id},
            exchange=EXCHANGE,
            routing_key=NEW,
            headers=headers,
            message_id="evt-1",
        )


@pytest.fixture
async def harness() -> AsyncIterator[Harness]:
    process = AsyncMock()
    broker = RabbitBroker()
    register_subscriber(broker, process, MAX_ATTEMPTS)
    result = Harness(broker, process)
    for name in (retry_queue(1), retry_queue(MAX_ATTEMPTS - 1), DLQ):
        capture(broker, result, name)
    async with TestRabbitBroker(broker):
        yield result


def capture(broker: RabbitBroker, result: Harness, name: str) -> None:
    @broker.subscriber(name, PAYMENTS_EXCHANGE)
    async def _(message: RabbitMessage) -> None:
        result.republished.append((name, message))


async def test_failure_goes_to_next_retry_queue_with_diagnostics(harness: Harness) -> None:
    harness.process.side_effect = RuntimeError("boom")
    await harness.deliver(str(uuid4()), {})

    ((queue, sent),) = harness.republished
    assert queue == retry_queue(1)
    assert sent.message_id == "evt-1"
    assert sent.headers[ATTEMPT_HEADER] == 2
    assert sent.headers[LAST_ERROR_HEADER] == "RuntimeError: boom"


async def test_last_attempt_goes_to_dlq(harness: Harness) -> None:
    harness.process.side_effect = RuntimeError("boom")
    await harness.deliver(str(uuid4()), {ATTEMPT_HEADER: MAX_ATTEMPTS})

    ((queue, sent),) = harness.republished
    assert queue == DLQ
    assert sent.headers[ATTEMPT_HEADER] == MAX_ATTEMPTS


async def test_success_republishes_nothing(harness: Harness) -> None:
    await harness.deliver(str(uuid4()), {})

    harness.process.assert_awaited_once()
    assert harness.republished == []


async def test_permanent_error_goes_to_dlq_without_retry(harness: Harness) -> None:
    request = httpx.Request("POST", "http://hook")
    response = httpx.Response(404, request=request)
    harness.process.side_effect = httpx.HTTPStatusError("nf", request=request, response=response)
    await harness.deliver(str(uuid4()), {})

    ((queue, sent),) = harness.republished
    assert queue == DLQ
    assert sent.headers[ATTEMPT_HEADER] == 1


async def test_database_outage_retries_without_consuming_attempt(harness: Harness) -> None:
    harness.process.side_effect = DBAPIError(
        "SELECT 1", None, Exception("connection is closed"), connection_invalidated=True
    )
    await harness.deliver(str(uuid4()), {ATTEMPT_HEADER: MAX_ATTEMPTS})

    ((queue, sent),) = harness.republished
    assert queue == retry_queue(MAX_ATTEMPTS - 1)
    assert sent.headers[ATTEMPT_HEADER] == MAX_ATTEMPTS
