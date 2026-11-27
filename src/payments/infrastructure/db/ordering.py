from collections.abc import Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

NEXT_SEQ = text(
    "INSERT INTO ordering_sequences (key, last_seq) VALUES (:key, 1) "
    "ON CONFLICT (key) DO UPDATE SET last_seq = ordering_sequences.last_seq + 1 "
    "RETURNING last_seq"
)


def ordering_key(metadata: Mapping[str, Any], field: str) -> str | None:
    value = metadata.get(field)
    if isinstance(value, bool) or not isinstance(value, str | int):
        return None
    return str(value) or None


async def next_seq(session: AsyncSession, key: str) -> int:
    seq: int = (await session.execute(NEXT_SEQ, {"key": key})).scalar_one()
    return seq
