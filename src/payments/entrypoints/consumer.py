import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import partial

import httpx
from faststream import FastStream

from payments.application.use_cases import ProcessPayment
from payments.infrastructure.config import Settings
from payments.infrastructure.db.engine import make_engine, make_session_factory
from payments.infrastructure.db.repository import SqlPaymentRepository
from payments.infrastructure.gateway import EmulatedGateway
from payments.infrastructure.messaging.broker import make_broker
from payments.infrastructure.messaging.subscriber import register_subscriber
from payments.infrastructure.messaging.topology import declare_topology
from payments.infrastructure.webhook import HttpWebhookNotifier


def app() -> FastStream:
    settings = Settings()
    logging.basicConfig(level=settings.log_level)
    broker = make_broker(settings.rabbitmq_url, settings.consumer_prefetch)
    engine = make_engine(settings.database_url)
    http = httpx.AsyncClient(timeout=settings.webhook_timeout)
    process = ProcessPayment(
        SqlPaymentRepository(make_session_factory(engine)),
        EmulatedGateway(
            settings.gateway_min_delay, settings.gateway_max_delay, settings.gateway_success_rate
        ),
        HttpWebhookNotifier(http),
        partial(datetime.now, UTC),
    )
    register_subscriber(broker, process, settings.max_attempts)

    async def declare() -> None:
        await broker.connect()
        await declare_topology(broker, settings.max_attempts, settings.retry_base_delay)

    @asynccontextmanager
    async def lifespan() -> AsyncIterator[None]:
        try:
            yield
        finally:
            await http.aclose()
            await engine.dispose()

    return FastStream(broker, lifespan=lifespan, on_startup=[declare])


if __name__ == "__main__":
    asyncio.run(app().run())
