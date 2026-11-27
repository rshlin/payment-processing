from faststream.rabbit import RabbitBroker
from faststream.rabbit.schemas import Channel


def make_broker(url: str) -> RabbitBroker:
    return RabbitBroker(url, default_channel=Channel(on_return_raises=True))
