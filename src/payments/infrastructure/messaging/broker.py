from faststream.rabbit import RabbitBroker
from faststream.rabbit.schemas import Channel


def make_broker(url: str, prefetch_count: int | None = None) -> RabbitBroker:
    channel = Channel(prefetch_count=prefetch_count, on_return_raises=True)
    return RabbitBroker(url, default_channel=channel)
