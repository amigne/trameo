"""Errors a person may see (ADR 0027).

Each carries an English message, a stable `code` the client translates, and the values the
message names (`params`). The API sends all three; a client that does not know the code
shows the English message.
"""

from typing import ClassVar


class UserError(Exception):
    """An expected error, shown to the person who caused it."""

    code: ClassVar[str] = "error"

    def __init__(self, message: str, /, *, code: str | None = None, **params: object) -> None:
        super().__init__(message)
        self.message = message
        self.params: dict[str, object] = params
        if code is not None:
            self.code = code  # type: ignore[misc]


def unexpected(exc: BaseException) -> bool:
    """Whether an error is a fault to log, the work after it going on. The document library
    reports its own faults (a Rust panic) outside `Exception`."""
    return isinstance(exc, Exception) or type(exc).__name__ == "PanicException"
