import asyncio
import logging
import random
from uuid import UUID

from payments.application.ports import Ordering
from payments.domain import Payment

logger = logging.getLogger(__name__)

DEDUP_WINDOW = 60.0


class EmulatedGateway:
    def __init__(self, min_delay: float, max_delay: float, success_rate: float) -> None:
        self._min_delay = min_delay
        self._max_delay = max_delay
        self._success_rate = success_rate
        self._charges: dict[UUID, asyncio.Task[bool]] = {}

    async def charge(self, payment: Payment, ordering: Ordering | None) -> bool:
        if payment.id not in self._charges:
            task = asyncio.create_task(self._decide(payment, ordering))
            self._charges[payment.id] = task
            task.add_done_callback(lambda _: self._forget_later(payment.id))
        return await asyncio.shield(self._charges[payment.id])

    def _forget_later(self, payment_id: UUID) -> None:
        asyncio.get_running_loop().call_later(DEDUP_WINDOW, self._charges.pop, payment_id, None)

    async def _decide(self, payment: Payment, ordering: Ordering | None) -> bool:
        if ordering is not None:
            logger.info("payment %s ordering %s seq %d", payment.id, ordering.key, ordering.seq)
        await asyncio.sleep(random.uniform(self._min_delay, self._max_delay))  # noqa: S311
        return random.random() < self._success_rate  # noqa: S311
