from typing import Any
from uuid import uuid4

import pytest

from payments.application.ports import Ordering
from payments.domain import PaymentCreated
from payments.infrastructure.db.ordering import ordering_key
from payments.infrastructure.messaging.messages import payload


def test_payload_without_ordering_is_payment_id_only() -> None:
    event = PaymentCreated(uuid4())

    assert payload(event, None) == {"payment_id": str(event.payment_id)}


def test_payload_with_ordering() -> None:
    assert payload(PaymentCreated(uuid4()), Ordering("acc-42", 7))["ordering"] == {
        "key": "acc-42",
        "seq": 7,
    }


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({"account_id": "acc"}, "acc"),
        ({"account_id": 42}, "42"),
        ({}, None),
        ({"account_id": ""}, None),
        ({"account_id": True}, None),
        ({"account_id": 1.5}, None),
        ({"account_id": None}, None),
        ({"account_id": ["a"]}, None),
    ],
)
def test_ordering_key(metadata: dict[str, Any], expected: str | None) -> None:
    assert ordering_key(metadata, "account_id") == expected
