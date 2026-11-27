import asyncio
import logging

from faststream.rabbit import RabbitBroker
from faststream.rabbit.schemas import Channel

from payments.infrastructure.config import Settings
from payments.infrastructure.db.engine import make_session_factory
from payments.infrastructure.messaging.relay import OutboxRelay
from payments.infrastructure.messaging.topology import declare_topology


async def main() -> None:
    settings = Settings()
    broker = RabbitBroker(settings.rabbitmq_url, default_channel=Channel(on_return_raises=True))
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
    logging.basicConfig(level=Settings().log_level)
    asyncio.run(main())
