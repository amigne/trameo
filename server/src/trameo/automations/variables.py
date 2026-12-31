"""{{variables}} of the settings of a step (ADR 0044).

`{{trigger.page.title}}`, `{{steps.<id>.<output>}}`, `{{error.message}}`, and the template
variables of ADR 0026 (`{{date}}`, `{{time}}`). A text that is only one variable keeps the
type of its value; unknown variables stay as written, as in templates.
"""

import math
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

VARIABLE = re.compile(r"\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}")
MISSING = object()
# Characters the variables of one step may bring into its settings, all of them together.
MAX_RESOLVED = 256_000
# Characters kept of what starts a run, of the outputs of a step, and of all of it together:
# they are saved after each step.
MAX_KEPT = 256_000
MAX_VARIABLES = 2_000_000
MAX_NESTING = 32


class TooLong(ValueError):
    """The settings of a step, once their variables are replaced, are too long."""


def size(value: Any) -> int:
    """About the number of characters of a value written as JSON."""
    total = 0
    waiting = [value]
    while waiting:
        current = waiting.pop()
        if isinstance(current, str):
            total += len(current) + 2
        elif isinstance(current, Mapping):
            total += 2 + sum(len(str(key)) + 4 for key in current)
            waiting += current.values()
        elif isinstance(current, list | tuple):
            total += 2 + len(current)
            waiting += current
        else:
            total += 8
    return total


def _storable(value: str) -> str:
    """`value` without what PostgreSQL refuses: null characters, and the halves of a
    surrogate pair, left by a cut in the middle of an emoji (#899)."""
    return value.replace("\0", "").encode("utf-8", "ignore").decode()


def kept(values: Mapping[str, Any], limit: int = MAX_KEPT) -> dict[str, Any]:
    """`values` as the variables of a run keep them: long texts cut, what goes past `limit`
    characters or is nested too deep left out, and nothing PostgreSQL cannot store."""
    return kept_part(values, limit)[0]


def kept_part(values: Mapping[str, Any], limit: int = MAX_KEPT) -> tuple[dict[str, Any], bool]:
    """`kept`, and whether something was cut or left out."""
    left = max(0, limit)
    cut = False

    def keep(value: Any, depth: int) -> Any:
        nonlocal left, cut
        if isinstance(value, str):
            cut = cut or len(value) > left
            value = _storable(value[:left])
            left -= len(value) + 2
            return value
        if isinstance(value, float) and not math.isfinite(value):
            return None
        if isinstance(value, Mapping | list | tuple):
            left -= 2
            if depth >= MAX_NESTING:
                cut = True
                return None
            if not isinstance(value, Mapping):
                items = []
                for item in value:
                    if left <= 0:
                        cut = True
                        break
                    left -= 1
                    items.append(keep(item, depth + 1))
                return items
            found = {}
            for key, item in value.items():
                name = _storable(str(key)[:MAX_KEPT])
                if left <= len(name):
                    cut = True
                    break
                left -= len(name) + 4
                found[name] = keep(item, depth + 1)
            return found
        left -= 8
        return value

    return {str(k): v for k, v in keep(values, 0).items()}, cut


def lookup(variables: Mapping[str, Any], path: str) -> Any:
    value: Any = variables
    for part in path.split("."):
        if isinstance(value, Mapping) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return MISSING
    return value


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ", ".join(_text(v) for v in value)
    return str(value)


def resolve(value: Any, variables: Mapping[str, Any], now: datetime) -> Any:
    """The settings with their variables replaced, recursively. Raises `TooLong` past
    `MAX_RESOLVED` characters of values."""
    scope = {"date": now.date().isoformat(), "time": now.strftime("%H:%M"), **variables}
    total = 0

    def take(path: str) -> Any:
        nonlocal total
        found = lookup(scope, path)
        if found is not MISSING:
            total += size(found)
            if total > MAX_RESOLVED:
                raise TooLong
        return found

    def replace(match: re.Match[str]) -> str:
        found = take(match.group(1))
        return match.group(0) if found is MISSING else _text(found)

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: walk(item) for key, item in value.items()}
        if isinstance(value, list):
            return [walk(item) for item in value]
        if not isinstance(value, str) or "{{" not in value:
            return value
        whole = VARIABLE.fullmatch(value.strip())
        if whole is not None:
            found = take(whole.group(1))
            return value if found is MISSING else found
        return VARIABLE.sub(replace, value)

    return walk(value)
