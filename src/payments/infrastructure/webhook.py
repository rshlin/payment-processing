import httpx

from payments.domain import Payment


class HttpWebhookNotifier:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def notify(self, payment: Payment) -> None:
        processed_at = payment.processed_at
        response = await self._client.post(
            payment.webhook_url,
            json={
                "payment_id": str(payment.id),
                "status": payment.status.value,
                "amount": str(payment.money.amount),
                "currency": payment.money.currency.value,
                "processed_at": processed_at.isoformat() if processed_at else None,
            },
        )
        response.raise_for_status()
