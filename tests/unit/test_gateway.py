import asyncio

import pytest

from payments.application.use_cases import CreatePayment
from payments.infrastructure.gateway import EmulatedGateway
from tests.fakes import InMemoryPaymentRepository, fixed_clock
from tests.unit.test_use_cases import COMMAND


async def test_charge_is_deduplicated_by_payment_id(monkeypatch: pytest.MonkeyPatch) -> None:
    decisions: list[float] = []

    def decide() -> float:
        decisions.append(0.5)
        return 0.5

    monkeypatch.setattr("payments.infrastructure.gateway.random.random", decide)
    payment = await CreatePayment(InMemoryPaymentRepository(), fixed_clock)(COMMAND)
    gateway = EmulatedGateway(0, 0, 0.9)

    charge = gateway.charge(payment, None)
    first, second = await asyncio.gather(charge, gateway.charge(payment, None))
    later = await gateway.charge(payment, None)

    assert (first, second, later) == (True, True, True)
    assert len(decisions) == 1
