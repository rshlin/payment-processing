import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import httpx
import pytest

from payments.api.app import create_app
from payments.api.handlers import PaymentHandlers
from payments.application.use_cases import CreatePayment, GetPayment
from tests.fakes import InMemoryPaymentRepository, fixed_clock

AUTH = {"X-API-Key": "k"}
BODY: dict[str, Any] = {
    "amount": "100.00",
    "currency": "RUB",
    "description": "order",
    "metadata": {"a": 1},
    "webhook_url": "http://webhook.invalid/hook",
}


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    store = InMemoryPaymentRepository()
    handlers = PaymentHandlers(CreatePayment(store, fixed_clock), GetPayment(store))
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


async def test_missing_key_is_401_before_body_parsing(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/api/v1/payments",
        content="{",
        headers={"Idempotency-Key": "k", "Content-Type": "application/json"},
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid API key"}


async def test_create_returns_202_and_get_returns_details(client: httpx.AsyncClient) -> None:
    created = await _create(client)
    fetched = await client.get(f"/api/v1/payments/{created.json()['payment_id']}", headers=AUTH)

    assert created.status_code == 202
    assert created.json()["status"] == "pending"
    assert fetched.status_code == 200
    assert fetched.json()["amount"] == "100.00"


async def test_conflicting_replay_is_409(client: httpx.AsyncClient) -> None:
    await _create(client)
    conflict = await _create(client, {**BODY, "amount": "200.00"})

    assert conflict.status_code == 409


@pytest.mark.parametrize("amount", ["0", "1.001", -1, "abc"])
async def test_invalid_amount_is_422(client: httpx.AsyncClient, amount: str | int) -> None:
    response = await _create(client, {**BODY, "amount": amount})

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)


@pytest.mark.parametrize(
    ("override", "error_type"),
    [
        ({"description": "a\x00b"}, "string_pattern_mismatch"),
        ({"webhook_url": "http://webhook.invalid/a\x00b"}, "string_pattern_mismatch"),
        ({"metadata": {"a": float("nan")}}, "json_invalid"),
        ({"metadata": {"a": [float("inf")]}}, "json_invalid"),
        ({"metadata": {"a": "\ud800"}}, "json_invalid"),
    ],
)
async def test_unstorable_input_is_422(
    client: httpx.AsyncClient, override: dict[str, Any], error_type: str
) -> None:
    headers = {**AUTH, "Idempotency-Key": "k", "Content-Type": "application/json"}
    response = await client.post(
        "/api/v1/payments", content=json.dumps({**BODY, **override}), headers=headers
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == error_type


async def test_numeric_amount_is_accepted(client: httpx.AsyncClient) -> None:
    created = await _create(client, {**BODY, "amount": 100.5})
    fetched = await client.get(f"/api/v1/payments/{created.json()['payment_id']}", headers=AUTH)

    assert created.status_code == 202
    assert fetched.json()["amount"] == "100.50"


async def test_unknown_payment_is_404(client: httpx.AsyncClient) -> None:
    response = await client.get(f"/api/v1/payments/{uuid4()}", headers=AUTH)

    assert response.status_code == 404
    assert "detail" in response.json()


async def test_malformed_webhook_url_is_422(client: httpx.AsyncClient) -> None:
    response = await _create(client, {**BODY, "webhook_url": "http://[::1"})

    assert response.status_code == 422
