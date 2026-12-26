"""Numbers as the devices hold them: floats, whole up to 2^53."""

import math
from collections.abc import Mapping
from typing import Any, Final

_MAX_WHOLE: Final = 2**53 - 1


def storable(value: Any) -> Any:
    """A value ready for a document. The devices do not read a whole number beyond 2^53 as a
    number, and the library of the server cannot write one beyond 64 bits. A number no float
    can hold becomes None."""
    if isinstance(value, int) and not isinstance(value, bool) and abs(value) > _MAX_WHOLE:
        try:
            return float(value)
        except OverflowError:
            return None
    if isinstance(value, Mapping):
        return {key: storable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [storable(item) for item in value]
    return value


def finite(value: float) -> bool:
    """Whether a float can hold the number."""
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


__all__ = ["finite", "storable"]
