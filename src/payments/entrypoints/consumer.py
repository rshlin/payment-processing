import asyncio
import logging
from datetime import UTC, datetime
from functools import partial

import httpx
from faststream import FastStream
from faststream.rabbit import RabbitBroker
from faststream.rabbit.schemas import Channel

from payments.application.use_cases import ProcessPayment
from payments.infrastructure.config import Settings
from payments.infrastructure.db.engine import make_session_factory
from payments.infrastructure.db.uow import SqlUnitOfWork
from payments.infrastructure.gateway import EmulatedGateway
from payments.infrastructure.messaging.consumer import register_consumer
from payments.infrastructure.messaging.topology import declare_topology
from payments.infrastructure.webhook import HttpWebhookNotifier


def app() -> FastStream:
    settings = Settings()
    broker = RabbitBroker(settings.rabbitmq_url, default_channel=Channel(on_return_raises=True))
    http = httpx.AsyncClient(timeout=settings.webhook_timeout)
    process = ProcessPayment(
        partial(SqlUnitOfWork, make_session_factory(settings.database_url)),
        EmulatedGateway(
            settings.gateway_min_delay, settings.gateway_max_delay, settings.gateway_success_rate
        ),
        HttpWebhookNotifier(http),
        partial(datetime.now, UTC),
    )
    register_consumer(broker, process, settings.max_attempts)

    async def declare() -> None:
        await broker.connect()
        await declare_topology(broker, settings.max_attempts, settings.retry_base_delay)

    return FastStream(broker, on_startup=[declare], on_shutdown=[http.aclose])


if __name__ == "__main__":
    logging.basicConfig(level=Settings().log_level)
    asyncio.run(app().run())
