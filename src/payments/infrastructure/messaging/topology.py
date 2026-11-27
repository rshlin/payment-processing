from faststream.rabbit import RabbitBroker, RabbitExchange, RabbitQueue

from payments.infrastructure.db.outbox import PAYMENT_CREATED

EXCHANGE = "payments"
NEW = "payments.new"
DLQ = "payments.dlq"
ROUTES = {PAYMENT_CREATED: NEW}

PAYMENTS_EXCHANGE = RabbitExchange(EXCHANGE)
NEW_QUEUE = RabbitQueue(
    NEW, arguments={"x-dead-letter-exchange": EXCHANGE, "x-dead-letter-routing-key": DLQ}
)


def retry_queue(n: int) -> str:
    return f"payments.retry.{n}"


def next_route(attempt: int, max_attempts: int) -> str:
    return retry_queue(attempt) if attempt < max_attempts else DLQ


async def declare_topology(broker: RabbitBroker, max_attempts: int, base_delay: float) -> None:
    exchange = await broker.declare_exchange(PAYMENTS_EXCHANGE)
    retries = [
        RabbitQueue(
            retry_queue(n),
            arguments={
                "x-message-ttl": int(base_delay * 1000 * 2 ** (n - 1)),
                "x-dead-letter-exchange": EXCHANGE,
                "x-dead-letter-routing-key": NEW,
            },
        )
        for n in range(1, max_attempts)
    ]
    for queue in (NEW_QUEUE, *retries, RabbitQueue(DLQ)):
        declared = await broker.declare_queue(queue)
        await declared.bind(exchange, routing_key=queue.routing())
