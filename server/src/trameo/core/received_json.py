"""JSON received from outside, held to what an answer and PostgreSQL can carry."""

import json
from typing import Any, NoReturn


def _not_json(name: str) -> NoReturn:
    raise ValueError(f"{name} is not JSON")


def received_json(raw: bytes) -> Any:
    """The value of `raw`. Raises `ValueError` for what is not JSON, `NaN` and the infinities
    included, for half a surrogate pair, and for a nesting too deep to be read."""
    try:
        value = json.loads(raw, parse_constant=_not_json)
        # `UnicodeEncodeError`, a `ValueError`, for half a surrogate pair.
        json.dumps(value, ensure_ascii=False).encode()
    except RecursionError:
        raise ValueError("nested too deep") from None
    return value
