from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from aio_pika.abc import FieldValue
from faststream.rabbit import RabbitBroker, RabbitMessage, TestRabbitBroker

from payments.infrastructure.messaging.messages import ATTEMPT_HEADER, LAST_ERROR_HEADER
from payments.infrastructure.messaging.subscriber import register_subscriber
from payments.infrastructure.messaging.topology import (
    DLQ,
    EXCHANGE,
    NEW,
    PAYMENTS_EXCHANGE,
    retry_queue,
)

if TYPE_CHECKING:
    from payments.application.use_cases import ProcessPayment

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
async def harness(request: pytest.FixtureRequest) -> AsyncIterator[Harness]:
    process = AsyncMock(side_effect=getattr(request, "param", None))
    broker = RabbitBroker()
    register_subscriber(broker, cast("ProcessPayment", process), MAX_ATTEMPTS)
    result = Harness(broker, process)
    for name in (retry_queue(1), retry_queue(2), DLQ):
        capture(broker, result, name)
    async with TestRabbitBroker(broker):
        yield result


def capture(broker: RabbitBroker, result: Harness, name: str) -> None:
    @broker.subscriber(name, PAYMENTS_EXCHANGE)
    async def _(message: RabbitMessage) -> None:
        result.republished.append((name, message))


@pytest.mark.parametrize("harness", [RuntimeError("boom")], indirect=True)
async def test_failure_goes_to_next_retry_queue_with_diagnostics(harness: Harness) -> None:
    await harness.deliver(str(uuid4()), {})

    ((queue, sent),) = harness.republished
    assert queue == retry_queue(1)
    assert sent.message_id == "evt-1"
    assert sent.headers[ATTEMPT_HEADER] == 2
    assert sent.headers[LAST_ERROR_HEADER] == "RuntimeError: boom"


@pytest.mark.parametrize("harness", [RuntimeError("boom")], indirect=True)
async def test_last_attempt_goes_to_dlq(harness: Harness) -> None:
    await harness.deliver(str(uuid4()), {ATTEMPT_HEADER: MAX_ATTEMPTS})

    ((queue, _),) = harness.republished
    assert queue == DLQ


async def test_success_republishes_nothing(harness: Harness) -> None:
    await harness.deliver(str(uuid4()), {})

    harness.process.assert_awaited_once()
    assert harness.republished == []
