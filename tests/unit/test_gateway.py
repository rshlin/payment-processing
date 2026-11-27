import asyncio

import pytest

from payments.infrastructure.gateway import EmulatedGateway
from tests.fakes import new_payment


async def test_charge_is_deduplicated_by_payment_id(monkeypatch: pytest.MonkeyPatch) -> None:
    decisions: list[float] = []

    def decide() -> float:
        decisions.append(0.5)
        return 0.5

    monkeypatch.setattr("payments.infrastructure.gateway.random.random", decide)
    payment = new_payment()
    gateway = EmulatedGateway(0, 0, 0.9)

    first, second = await asyncio.gather(
        gateway.charge(payment, None), gateway.charge(payment, None)
    )
    later = await gateway.charge(payment, None)

    assert (first, second, later) == (True, True, True)
    assert len(decisions) == 1
