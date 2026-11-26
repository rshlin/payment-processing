import asyncio
import random

from payments.domain import Payment


class EmulatedGateway:
    def __init__(self, min_delay: float, max_delay: float, success_rate: float) -> None:
        self._min_delay = min_delay
        self._max_delay = max_delay
        self._success_rate = success_rate

    async def charge(self, payment: Payment) -> bool:  # noqa: ARG002
        await asyncio.sleep(random.uniform(self._min_delay, self._max_delay))  # noqa: S311
        return random.random() < self._success_rate  # noqa: S311
