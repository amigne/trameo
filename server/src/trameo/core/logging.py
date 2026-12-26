"""Structured JSON logging on standard output."""

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Final, override
from urllib.parse import parse_qsl, urlencode


class JsonFormatter(logging.Formatter):
    @override
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


# Secrets that travel in a request's address (#288): an invitation token or the secret of
# an incoming webhook (#360) in the path, and query parameters that are tickets or
# addresses given by someone.
_PATH_SECRET: Final = re.compile(r"(/invitations/token/|/hooks/)[^/?#]+")
_QUERY_SECRETS: Final = frozenset({"ticket", "token", "url"})
MASK: Final = "***"


def redact_target(target: str) -> str:
    """A request's path and query string, without the secrets they may carry."""
    path, sep, query = target.partition("?")
    path = _PATH_SECRET.sub(rf"\g<1>{MASK}", path)
    if not sep:
        return path
    pairs = parse_qsl(query, keep_blank_values=True)
    if not any(name in _QUERY_SECRETS for name, _ in pairs):
        return f"{path}?{query}"
    cleaned = [(name, MASK if name in _QUERY_SECRETS else value) for name, value in pairs]
    return f"{path}?{urlencode(cleaned, safe='*/:')}"


class AccessLogRedactor(logging.Filter):
    """Masks the secrets of the addresses Uvicorn writes in its logs (#288): the access
    log (`client, method, path with query, version, status`) and the WebSocket lines of
    `uvicorn.error` (`client, path with query`). Every argument that is a path is cleaned."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and any(isinstance(a, str) and a[:1] == "/" for a in args):
            record.args = tuple(
                redact_target(a) if isinstance(a, str) and a[:1] == "/" else a for a in args
            )
        return True


# Loggers of the HTTP client, which write the full address of each request sent: webhooks,
# push endpoints and covers have their secret in it.
_CLIENT_LOGGERS: Final = ("httpx", "httpcore")

# Uvicorn's loggers that write request addresses.
_REQUEST_LOGGERS: Final = ("uvicorn.access", "uvicorn.error")


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in _CLIENT_LOGGERS:
        # Whatever the level asked for.
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in _REQUEST_LOGGERS:
        logger = logging.getLogger(name)
        if not any(isinstance(f, AccessLogRedactor) for f in logger.filters):
            logger.addFilter(AccessLogRedactor())
