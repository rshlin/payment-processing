from datetime import UTC, datetime
from functools import partial

from fastapi import FastAPI

from payments.api.app import create_app
from payments.api.handlers import PaymentHandlers
from payments.application.use_cases import CreatePayment, GetPayment
from payments.infrastructure.config import Settings
from payments.infrastructure.db.engine import make_session_factory
from payments.infrastructure.db.uow import SqlUnitOfWork


def app() -> FastAPI:
    settings = Settings()
    uow = partial(SqlUnitOfWork, make_session_factory(settings.database_url))
    handlers = PaymentHandlers(CreatePayment(uow, partial(datetime.now, UTC)), GetPayment(uow))
    return create_app(handlers, settings.api_key.get_secret_value())
