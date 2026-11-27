import asyncio
import logging
import signal

from payments.infrastructure.config import Settings
from payments.infrastructure.db.engine import make_engine, make_session_factory
from payments.infrastructure.messaging.broker import make_broker
from payments.infrastructure.messaging.relay import OutboxRelay
from payments.infrastructure.messaging.topology import declare_topology


async def main() -> None:
    settings = Settings()
    logging.basicConfig(level=settings.log_level)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    broker = make_broker(settings.rabbitmq_url)
    engine = make_engine(settings.database_url)
    try:
        async with broker:
            await declare_topology(broker, settings.max_attempts, settings.retry_base_delay)
            relay = OutboxRelay(
                make_session_factory(engine),
                broker,
                settings.outbox_batch_size,
                settings.outbox_poll_interval,
                settings.outbox_publish_timeout,
                settings.outbox_retention,
            )
            await relay.run(stop)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
