"""Version of the module API and the ranges modules declare (#226, ADR 0048).

The API follows semantic versioning: a module written for 1.x keeps working with every 1.y
(y ≥ x); 2.0 may remove what 1.x deprecated. A module declares the range it supports with
comparators separated by commas or spaces: `^1.0`, `~1.2`, `>=1.0,<2`, `1.0.0`, `*`.
"""

import re

API_VERSION = "1.0.0"

_VERSION = re.compile(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?$")
_COMPARATOR = re.compile(r"^(\^|~|>=|<=|>|<|=)?\s*(\S+)$")


class RangeError(ValueError):
    pass


def _parse(text: str) -> tuple[tuple[int, int, int], int]:
    """A version and how many of its parts were written."""
    found = _VERSION.match(text.strip())
    if not found:
        raise RangeError(f"not a version: “{text}”")
    parts = [int(p) for p in found.groups() if p is not None]
    given = len(parts)
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2]), given


def _bump(version: tuple[int, int, int], index: int) -> tuple[int, int, int]:
    if index == 0:
        return (version[0] + 1, 0, 0)
    if index == 1:
        return (version[0], version[1] + 1, 0)
    return (version[0], version[1], version[2] + 1)


def _satisfies(version: tuple[int, int, int], comparator: str) -> bool:
    if comparator in ("*", "x"):
        return True
    found = _COMPARATOR.match(comparator)
    if not found:
        raise RangeError(f"not a comparator: “{comparator}”")
    op, text = found.group(1) or "=", found.group(2)
    target, given = _parse(text)
    if op == "^":
        # Same major; for 0.x, same minor.
        upper = _bump(target, 0 if target[0] > 0 or given == 1 else 1)
        return target <= version < upper
    if op == "~":
        upper = _bump(target, 0 if given == 1 else 1)
        return target <= version < upper
    if op == "=":
        if given == 3:
            return version == target
        return target <= version < _bump(target, given - 1)
    return {
        ">=": version >= target,
        "<=": version <= target,
        ">": version > target,
        "<": version < target,
    }[op]


def check_range(range_text: str) -> None:
    """Raises `RangeError` for a range that cannot be read."""
    supports(range_text, "0.0.0")


def supports(range_text: str, version: str = API_VERSION) -> bool:
    """Whether `version` (by default this API's) is in `range_text`. Raises `RangeError`
    for a range that cannot be read."""
    text = range_text.strip()
    if not text:
        raise RangeError("empty range")
    current, _ = _parse(version)
    comparators = [
        c for c in re.split(r"[\s,]+", re.sub(r"(>=|<=|>|<|=|\^|~)\s+", r"\1", text)) if c
    ]
    return all(_satisfies(current, c) for c in comparators)
