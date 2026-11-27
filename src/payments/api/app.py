from collections.abc import Awaitable, Callable
from importlib.resources import files
from typing import Any

import yaml
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.types import Lifespan

from payments.api.auth import ApiKeyMiddleware
from payments.api.generated.routes import PaymentsApi, build_router
from payments.api.strict_json import StrictJsonRoute
from payments.application.errors import IdempotencyConflictError, PaymentNotFoundError


def _error_handler(status_code: int) -> Callable[[Request, Exception], Awaitable[JSONResponse]]:
    async def handle(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=status_code)

    return handle


def create_app(
    handlers: PaymentsApi, api_key: str, lifespan: Lifespan[FastAPI] | None = None
) -> FastAPI:
    spec: dict[str, Any] = yaml.safe_load((files("payments.api") / "openapi.yaml").read_text())
    app = FastAPI(title="Payment Processing API", lifespan=lifespan)
    app.openapi = lambda: spec  # type: ignore[method-assign]
    router = build_router(handlers, StrictJsonRoute)
    app.include_router(router)
    app.add_middleware(ApiKeyMiddleware, api_key=api_key)
    app.add_exception_handler(PaymentNotFoundError, _error_handler(404))
    app.add_exception_handler(IdempotencyConflictError, _error_handler(409))
    return app
