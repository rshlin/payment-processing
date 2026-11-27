from collections.abc import AsyncIterator
from functools import partial
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest

from payments.api.app import create_app
from payments.api.handlers import PaymentHandlers
from payments.application.use_cases import CreatePayment, GetPayment
from payments.domain import Payment, PaymentCreated
from tests.fakes import InMemoryUnitOfWork, fixed_clock

AUTH = {"X-API-Key": "k"}
BODY: dict[str, Any] = {
    "amount": "100.00",
    "currency": "RUB",
    "description": "order",
    "metadata": {"a": 1},
    "webhook_url": "https://example.com/hook",
}


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    uow = partial(InMemoryUnitOfWork, dict[UUID, Payment](), list[PaymentCreated](), {})
    handlers = PaymentHandlers(CreatePayment(uow, fixed_clock), GetPayment(uow))
    transport = httpx.ASGITransport(app=create_app(handlers, "k"))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


async def _create(
    client: httpx.AsyncClient, body: dict[str, Any] = BODY, key: str = "idem-1"
) -> httpx.Response:
    return await client.post(
        "/api/v1/payments", json=body, headers={**AUTH, "Idempotency-Key": key}
    )


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
async def test_missing_or_wrong_key_is_401(
    client: httpx.AsyncClient, headers: dict[str, str]
) -> None:
    response = await client.get(f"/api/v1/payments/{uuid4()}", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid API key"}


async def test_create_returns_202_and_get_returns_details(client: httpx.AsyncClient) -> None:
    created = await _create(client)
    fetched = await client.get(f"/api/v1/payments/{created.json()['payment_id']}", headers=AUTH)

    assert created.status_code == 202
    assert created.json()["status"] == "pending"
    assert fetched.status_code == 200
    assert fetched.json()["amount"] == "100.00"


async def test_unparseable_but_pattern_valid_webhook_url_round_trips(
    client: httpx.AsyncClient,
) -> None:
    url = "http://host:99999/x"
    created = await _create(client, {**BODY, "webhook_url": url})
    fetched = await client.get(f"/api/v1/payments/{created.json()['payment_id']}", headers=AUTH)

    assert created.status_code == 202
    assert fetched.status_code == 200
    assert fetched.json()["webhook_url"] == url


async def test_replay_and_conflict(client: httpx.AsyncClient) -> None:
    first = await _create(client)
    replay = await _create(client)
    conflict = await _create(client, {**BODY, "amount": "200.00"})

    assert replay.json()["payment_id"] == first.json()["payment_id"]
    assert conflict.status_code == 409


@pytest.mark.parametrize("amount", ["0", "1.001"])
async def test_invalid_amount_is_422(client: httpx.AsyncClient, amount: str) -> None:
    response = await _create(client, {**BODY, "amount": amount})

    assert response.status_code == 422


async def test_unknown_payment_is_404(client: httpx.AsyncClient) -> None:
    response = await client.get(f"/api/v1/payments/{uuid4()}", headers=AUTH)

    assert response.status_code == 404
    assert "detail" in response.json()
