"""Text the server writes for a person, in that person's language (ADR 0027).

The source text is English, with `{name}` placeholders; `trameo.core.locales` holds the
translations. The language of the work at hand is a context variable: a request takes the
language of its account (else of the browser, else of the instance), an import the language
of the person who started it. `asyncio.to_thread` carries it into worker threads.
"""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar

from trameo.core.locales import CATALOGS

SOURCE_LANGUAGE = "en"
LANGUAGES: tuple[str, ...] = (SOURCE_LANGUAGE, *CATALOGS)

_language: ContextVar[str] = ContextVar("trameo_language", default=SOURCE_LANGUAGE)


def language_of(locale: str | None) -> str | None:
    """The language of a locale (`fr-CH` → `fr`), if Trameo speaks it."""
    if not locale:
        return None
    language = locale.split("-")[0].split("_")[0].strip().lower()
    return language if language in LANGUAGES else None


def best_language(accept_language: str | None) -> str | None:
    """The first language of an `Accept-Language` header that Trameo speaks."""
    weighted: list[tuple[float, int, str]] = []
    for index, part in enumerate((accept_language or "").split(",")):
        tag, _, rest = part.strip().partition(";")
        quality = 1.0
        if rest.strip().startswith("q="):
            try:
                quality = float(rest.strip()[2:])
            except ValueError:
                quality = 0.0
        weighted.append((-quality, index, tag))
    for quality, _, tag in sorted(weighted):
        language = language_of(tag)
        if language is not None and quality < 0:
            return language
    return None


def current_language() -> str:
    return _language.get()


def set_language(language: str) -> None:
    """Sets the language of the work at hand (the current request)."""
    _language.set(language if language in LANGUAGES else SOURCE_LANGUAGE)


@contextmanager
def speaking(language: str | None) -> Iterator[None]:
    """Runs a block in a language (an import, a job)."""
    token = _language.set(language if language in LANGUAGES else SOURCE_LANGUAGE)
    try:
        yield
    finally:
        _language.reset(token)


def tr(text: str, /, **params: object) -> str:
    """`text` in the current language, its placeholders filled."""
    catalog = CATALOGS.get(_language.get())
    template = catalog.get(text, text) if catalog else text
    return template.format(**params) if params else template


def join(items: Sequence[str]) -> str:
    """Items of a list in a sentence."""
    return ", ".join(items)


__all__ = [
    "LANGUAGES",
    "SOURCE_LANGUAGE",
    "best_language",
    "current_language",
    "join",
    "language_of",
    "set_language",
    "speaking",
    "tr",
]
