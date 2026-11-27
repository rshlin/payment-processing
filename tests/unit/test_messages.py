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
    ("metadata", "pointer", "expected"),
    [
        ({"account_id": "acc"}, "/account_id", "acc"),
        ({"account": {"id": 42}}, "/account/id", "42"),
        ({"a/b": "x"}, "/a~1b", "x"),
        ({"m~n": "y"}, "/m~0n", "y"),
        ({"accounts": ["acc"]}, "/accounts/0", "acc"),
        ({}, "/account_id", None),
        ({"account_id": ""}, "/account_id", None),
        ({"account_id": True}, "/account_id", None),
        ({"account_id": 1.5}, "/account_id", None),
        ({"account_id": None}, "/account_id", None),
        ({"account_id": ["a"]}, "/account_id", None),
        ({"accounts": ["acc"]}, "/accounts/01", None),
    ],
)
def test_ordering_key(metadata: dict[str, Any], pointer: str, expected: str | None) -> None:
    assert ordering_key(metadata, pointer) == expected
