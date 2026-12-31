"""Values the API refuses whatever the route (#901): what PostgreSQL cannot hold, or what no
answer can carry. Without these checks, they reach the database and answer 500."""

import json
import math
import re
from collections.abc import Iterator
from datetime import MAXYEAR, MINYEAR, UTC, datetime
from typing import Annotated, Any, Final

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from pydantic import AfterValidator, AwareDatetime, Field
from starlette.datastructures import FormData

MAX_ROW_ID: Final = 2**63 - 1

# The number of a row, or an offset: a `bigint`.
RowId = Annotated[int, Field(ge=0, le=MAX_ROW_ID)]


def _in_calendar(value: datetime) -> datetime:
    """Refuses a moment out of the calendar in another time zone, or a year away from it."""
    try:
        year = value.astimezone(UTC).year
    except OverflowError:
        year = MINYEAR
    if not MINYEAR < year < MAXYEAR:
        raise ValueError("This date is out of range")
    return value


Moment = Annotated[AwareDatetime, AfterValidator(_in_calendar)]

# What a body holds when it may carry one of the refused values: null characters and
# surrogates are escaped, or written as bytes `json` accepts though they are not UTF-8.
_SUSPECT: Final = re.compile(rb"\\u0000|\\u[dD][89a-fA-F]|\xed[\xa0-\xbf]|NaN|Infinity")


# Routes that remove these characters themselves: from the name of a file sent or imported,
# and from a run made on a device, which would otherwise be lost.
_CLEANED: Final = {
    "query": {"uploadFile", "startImport", "importWorkspace", "saveReadingImage"},
    "body": {"sendButtonDeviceRun"},
}


def _refused(value: str) -> str | None:
    if "\0" in value:
        return "a null character"
    try:
        value.encode()
    except UnicodeEncodeError:
        return "half of a surrogate pair"
    return None


def _problems(value: Any) -> Iterator[str]:
    waiting = [value]
    while waiting:
        item = waiting.pop()
        if isinstance(item, str):
            problem = _refused(item)
            if problem is not None:
                yield problem
        elif isinstance(item, float) and not math.isfinite(item):
            yield "a number that is not finite"
        elif isinstance(item, dict):
            waiting += item.keys()
            waiting += item.values()
        elif isinstance(item, list | tuple):
            waiting += item


def _check(place: str, value: Any) -> None:
    problem = next(_problems(value), None)
    if problem is not None:
        # Without the value: it may be a password, and an answer could not carry it.
        raise RequestValidationError(
            [{"type": "invalid_value", "loc": (place,), "msg": f"The value holds {problem}"}]
        )


async def check_values(request: Request) -> None:
    """Refuses (422) the texts and numbers above, before the route reads them. The content of
    an uploaded file is not read."""
    route = request.scope.get("route")
    operation = getattr(route, "operation_id", None)
    _check("path", list(request.path_params.values()))
    if operation not in _CLEANED["query"]:
        _check("query", request.query_params.multi_items())
    if getattr(route, "body_field", None) is None or operation in _CLEANED["body"]:
        return
    # Read already by FastAPI, which kept it: as a form, or as bytes.
    form = getattr(request, "_form", None)
    if isinstance(form, FormData):
        _check("body", form.multi_items())
        return
    raw = getattr(request, "_body", b"")
    if _SUSPECT.search(raw):
        try:
            value = json.loads(raw)
        except ValueError, RecursionError:
            return  # refused by FastAPI
        _check("body", value)
