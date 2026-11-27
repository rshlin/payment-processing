import asyncio
import logging

from payments.infrastructure.config import Settings
from payments.infrastructure.db.engine import make_session_factory
from payments.infrastructure.messaging.broker import make_broker
from payments.infrastructure.messaging.relay import OutboxRelay
from payments.infrastructure.messaging.topology import declare_topology


async def main() -> None:
    settings = Settings()
    logging.basicConfig(level=settings.log_level)
    broker = make_broker(settings.rabbitmq_url)
    async with broker:
        await declare_topology(broker, settings.max_attempts, settings.retry_base_delay)
        relay = OutboxRelay(
            make_session_factory(settings.database_url),
            broker,
            settings.outbox_batch_size,
            settings.outbox_poll_interval,
        )
        await relay.run()


if __name__ == "__main__":
    asyncio.run(main())
