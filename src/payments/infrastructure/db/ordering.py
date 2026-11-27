from typing import Any

from jsonpointer import resolve_pointer


def ordering_key(metadata: dict[str, Any], pointer: str) -> str | None:
    value = resolve_pointer(metadata, pointer, None)
    if isinstance(value, bool) or not isinstance(value, str | int):
        return None
    return str(value) or None
