from typing import Any

import pytest

from payments.infrastructure.db.ordering import ordering_key


@pytest.mark.parametrize(
    ("metadata", "pointer", "expected"),
    [({"account": {"id": 42}}, "/account/id", "42"), ({}, "/account_id", None)],
)
def test_ordering_key(metadata: dict[str, Any], pointer: str, expected: str | None) -> None:
    assert ordering_key(metadata, pointer) == expected
