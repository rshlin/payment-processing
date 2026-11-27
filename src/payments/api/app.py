from collections.abc import Awaitable, Callable
from importlib.resources import files
from typing import Any

import yaml
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from payments.api.auth import api_key_guard
from payments.api.generated.routes import PaymentsApi, build_router
from payments.api.strict_json import StrictJsonRoute
from payments.application.errors import IdempotencyConflictError, PaymentNotFoundError
from payments.domain import DomainError


def _error_handler(status_code: int) -> Callable[[Request, Exception], Awaitable[JSONResponse]]:
    async def handle(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=status_code)

    return handle


def create_app(handlers: PaymentsApi, api_key: str) -> FastAPI:
    spec: dict[str, Any] = yaml.safe_load((files("payments.api") / "openapi.yaml").read_text())
    app = FastAPI(title="Payment Processing API")
    app.openapi = lambda: spec  # type: ignore[method-assign]
    router = build_router(handlers, StrictJsonRoute)
    app.include_router(router, dependencies=[Depends(api_key_guard(api_key))])
    app.add_exception_handler(PaymentNotFoundError, _error_handler(404))
    app.add_exception_handler(IdempotencyConflictError, _error_handler(409))
    app.add_exception_handler(DomainError, _error_handler(422))
    return app
