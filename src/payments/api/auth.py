import secrets
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

_api_key_header = APIKeyHeader(name="X-API-Key", scheme_name="ApiKey", auto_error=False)


def api_key_guard(expected: str) -> Callable[..., Awaitable[None]]:
    async def guard(provided: str | None = Security(_api_key_header)) -> None:
        if provided is None or not secrets.compare_digest(provided.encode(), expected.encode()):
            raise HTTPException(status_code=401, detail="Invalid API key")

    return guard
