from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from payments.domain.errors import InvalidAmountError

CENT = Decimal("0.01")


class Currency(StrEnum):
    RUB = "RUB"
    USD = "USD"
    EUR = "EUR"


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: Currency

    def __post_init__(self) -> None:
        quantized = self.amount.quantize(CENT)
        if self.amount <= 0 or self.amount != quantized:
            raise InvalidAmountError("amount must be positive with at most 2 decimal places")
        object.__setattr__(self, "amount", quantized)
