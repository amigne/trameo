"""{{variables}} of the settings of a step (ADR 0038).

`{{trigger.page.title}}`, `{{steps.<id>.<output>}}`, `{{error.message}}`, and the template
variables of ADR 0026 (`{{date}}`, `{{time}}`). A text that is only one variable keeps the
type of its value; unknown variables stay as written, as in templates.
"""

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

VARIABLE = re.compile(r"\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}")
MISSING = object()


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
    """The settings with their variables replaced, recursively."""
    if isinstance(value, dict):
        return {key: resolve(item, variables, now) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(item, variables, now) for item in value]
    if not isinstance(value, str) or "{{" not in value:
        return value
    scope = {"date": now.date().isoformat(), "time": now.strftime("%H:%M"), **variables}
    whole = VARIABLE.fullmatch(value.strip())
    if whole is not None:
        found = lookup(scope, whole.group(1))
        return value if found is MISSING else found

    def replace(match: re.Match[str]) -> str:
        found = lookup(scope, match.group(1))
        return match.group(0) if found is MISSING else _text(found)

    return VARIABLE.sub(replace, value)
