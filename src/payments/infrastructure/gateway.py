import asyncio
import logging
import random
from typing import TYPE_CHECKING

from payments.application.ports import Ordering
from payments.domain import Payment

if TYPE_CHECKING:
    from uuid import UUID

logger = logging.getLogger(__name__)


class EmulatedGateway:
    def __init__(self, min_delay: float, max_delay: float, success_rate: float) -> None:
        self._min_delay = min_delay
        self._max_delay = max_delay
        self._success_rate = success_rate
        self._charges: dict[UUID, asyncio.Task[bool]] = {}

    async def charge(self, payment: Payment, ordering: Ordering | None) -> bool:
        if payment.id not in self._charges:
            self._charges[payment.id] = asyncio.create_task(self._decide(payment, ordering))
        return await asyncio.shield(self._charges[payment.id])

    async def _decide(self, payment: Payment, ordering: Ordering | None) -> bool:
        if ordering is not None:
            logger.info("payment %s ordering %s seq %d", payment.id, ordering.key, ordering.seq)
        await asyncio.sleep(random.uniform(self._min_delay, self._max_delay))  # noqa: S311
        return random.random() < self._success_rate  # noqa: S311
