import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import partial

from fastapi import FastAPI

from payments.api.app import create_app
from payments.api.handlers import PaymentHandlers
from payments.application.use_cases import CreatePayment, GetPayment
from payments.infrastructure.config import Settings
from payments.infrastructure.db.engine import make_engine, make_session_factory
from payments.infrastructure.db.repository import SqlPaymentRepository


def app() -> FastAPI:
    settings = Settings()
    logging.basicConfig(level=settings.log_level)
    # uvicorn sets its own logger levels
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).setLevel(settings.log_level)
    engine = make_engine(settings.database_url)
    repository = SqlPaymentRepository(make_session_factory(engine), settings.ordering_key_pointer)
    handlers = PaymentHandlers(
        CreatePayment(repository, partial(datetime.now, UTC)), GetPayment(repository)
    )
    api = create_app(handlers, settings.api_key.get_secret_value())
    router_lifespan = api.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            async with router_lifespan(app):
                yield
        finally:
            await engine.dispose()

    api.router.lifespan_context = lifespan
    return api
