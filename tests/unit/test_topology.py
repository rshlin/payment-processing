import pytest

from payments.infrastructure.messaging.topology import next_route


@pytest.mark.parametrize(
    ("attempt", "expected"),
    [(1, "payments.retry.1"), (2, "payments.retry.2"), (3, "payments.dlq")],
)
def test_next_route(attempt: int, expected: str) -> None:
    assert next_route(attempt, max_attempts=3) == expected
