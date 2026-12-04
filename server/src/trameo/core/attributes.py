"""Built-in page attributes (#4) shared by the documents and the imports: other names
of a page, and days of journal pages."""

import re
import unicodedata
from datetime import date

MAX_ALIASES = 20
MAX_ALIAS = 200


def clean_aliases(values: object) -> list[str]:
    """Other names of a page, cleaned like `cleanAliases` (`packages/workspace`): spaces
    folded, empty and repeated ones (case ignored) dropped, at most `MAX_ALIASES`."""
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list | tuple):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not isinstance(value, str):
            continue
        alias = " ".join(unicodedata.normalize("NFC", value).split())[:MAX_ALIAS]
        key = alias.lower()
        if not alias or key in seen:
            continue
        seen.add(key)
        out.append(alias)
        if len(out) >= MAX_ALIASES:
            break
    return out


_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_day(value: object) -> bool:
    """A calendar day `YYYY-MM-DD` that exists, like `isDay` (`packages/workspace`)."""
    if not isinstance(value, str) or not _DAY.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True
