import asyncio
import logging
from datetime import UTC, datetime
from functools import partial

import httpx
from faststream import FastStream
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from payments.application.use_cases import ProcessPayment
from payments.infrastructure.config import Settings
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
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    http = httpx.AsyncClient(timeout=settings.webhook_timeout)
    process = ProcessPayment(
        SqlPaymentRepository(async_sessionmaker(engine)),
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

    async def release() -> None:
        await http.aclose()
        await engine.dispose()

    return FastStream(broker, on_startup=[declare], after_shutdown=[release])


if __name__ == "__main__":
    asyncio.run(app().run())
