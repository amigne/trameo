"""Other names of a page (#4), shared by the documents and the imports."""

import unicodedata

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
