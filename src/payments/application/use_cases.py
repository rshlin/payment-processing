import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from payments.application.errors import IdempotencyConflictError, PaymentNotFoundError
from payments.application.ports import (
    Clock,
    Ordering,
    PaymentGateway,
    UnitOfWorkFactory,
    WebhookNotifier,
)
from payments.domain import Currency, Money, Payment, PaymentStatus


@dataclass(frozen=True)
class CreatePaymentCommand:
    idempotency_key: str
    amount: Decimal
    currency: Currency
    description: str
    metadata: dict[str, Any]
    webhook_url: str


def _fingerprint(cmd: CreatePaymentCommand, money: Money) -> str:
    body = {
        "amount": str(money.amount),
        "currency": cmd.currency.value,
        "description": cmd.description,
        "metadata": cmd.metadata,
        "webhook_url": cmd.webhook_url,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


async def _load(uow: UnitOfWorkFactory, payment_id: UUID) -> Payment:
    async with uow() as unit:
        payment = await unit.payments.get(payment_id)
    if payment is None:
        raise PaymentNotFoundError(f"payment {payment_id} not found")
    return payment


@dataclass(frozen=True)
class CreatePayment:
    uow: UnitOfWorkFactory
    clock: Clock

    async def __call__(self, cmd: CreatePaymentCommand) -> Payment:
        money = Money(cmd.amount, cmd.currency)
        request_hash = _fingerprint(cmd, money)
        payment = Payment.create(
            money=money,
            description=cmd.description,
            metadata=cmd.metadata,
            webhook_url=cmd.webhook_url,
            now=self.clock(),
        )
        async with self.uow() as unit:
            if await unit.payments.add(
                payment, idempotency_key=cmd.idempotency_key, request_hash=request_hash
            ):
                await unit.commit()
                return payment
            existing = await unit.payments.get_by_idempotency_key(cmd.idempotency_key)
        if existing is None:
            raise RuntimeError("idempotency key is missing after a failed add")
        stored, stored_hash = existing
        if stored_hash != request_hash:
            raise IdempotencyConflictError("idempotency key was used with a different request body")
        return stored


@dataclass(frozen=True)
class GetPayment:
    uow: UnitOfWorkFactory

    async def __call__(self, payment_id: UUID) -> Payment:
        return await _load(self.uow, payment_id)


@dataclass(frozen=True)
class ProcessPayment:
    uow: UnitOfWorkFactory
    gateway: PaymentGateway
    notifier: WebhookNotifier
    clock: Clock

    async def __call__(self, payment_id: UUID, ordering: Ordering | None) -> None:
        payment = await _load(self.uow, payment_id)
        if payment.status is PaymentStatus.PENDING:
            payment = await self._settle(payment, ordering)
        await self.notifier.notify(payment)

    async def _settle(self, payment: Payment, ordering: Ordering | None) -> Payment:
        # The gateway is called outside any unit so no transaction is held meanwhile.
        payment.complete(succeeded=await self.gateway.charge(payment, ordering), now=self.clock())
        async with self.uow() as unit:
            if await unit.payments.save_outcome(payment):
                await unit.commit()
                return payment
        return await _load(self.uow, payment.id)
