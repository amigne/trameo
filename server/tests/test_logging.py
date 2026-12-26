"""Secrets kept out of the logs (#288)."""

import json
import logging

import pytest

from trameo.core import logging as trameo_logging
from trameo.core.logging import AccessLogRedactor, JsonFormatter, redact_target


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/api/v1/invitations/token/abcDEF_123-x", "/api/v1/invitations/token/***"),
        ("/api/v1/invitations/token/abc/accept", "/api/v1/invitations/token/***/accept"),
        # The secret URL of an incoming webhook (#360).
        ("/api/v1/hooks/trh_secret123", "/api/v1/hooks/***"),
        ("/api/v1/hooks/trh_secret123?source=ci", "/api/v1/hooks/***?source=ci"),
        ("/api/v1/automations/abc/hook", "/api/v1/automations/abc/hook"),
        ("/sync?ticket=trs_secret&generation=4", "/sync?ticket=***&generation=4"),
        (
            "/api/v1/covers/external?url=https%3A%2F%2Fexample.org%2Fa.png%3Fk%3Ds",
            "/api/v1/covers/external?url=***",
        ),
        ("/api/v1/search?q=budget&limit=5", "/api/v1/search?q=budget&limit=5"),
        ("/readyz", "/readyz"),
    ],
)
def test_redact_target(target: str, expected: str) -> None:
    assert redact_target(target) == expected


def test_access_log_line_holds_no_invitation_token() -> None:
    """`configure_logging` puts the filter on Uvicorn's loggers once; a line of the access
    log then holds no token. The record goes through the filters and the formatter by hand:
    other tests (a live Uvicorn) may change the logger's level or propagation."""
    root = logging.getLogger()
    loggers = [logging.getLogger(name) for name in ("uvicorn.access", "uvicorn.error")]
    saved = (root.handlers[:], root.level, [logger.filters[:] for logger in loggers])
    try:
        trameo_logging.configure_logging("INFO")
        trameo_logging.configure_logging("INFO")  # once more: one filter only
        for logger in loggers:
            assert sum(isinstance(f, AccessLogRedactor) for f in logger.filters) == 1
        access = loggers[0]
        record = access.makeRecord(
            access.name,
            logging.INFO,
            __file__,
            1,
            '%s - "%s %s HTTP/%s" %d',
            ("203.0.113.5:4000", "GET", "/api/v1/invitations/token/s3cr3t-T0ken", "1.1", 200),
            None,
        )
        assert access.filter(record)
        line = json.loads(JsonFormatter().format(record))
    finally:
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])
        for logger, filters in zip(loggers, saved[2], strict=True):
            logger.filters[:] = filters
    assert "s3cr3t" not in line["msg"]
    assert "/api/v1/invitations/token/*** HTTP/1.1" in line["msg"]


def test_websocket_line_holds_no_ticket() -> None:
    record = logging.LogRecord(
        "uvicorn.error",
        logging.INFO,
        __file__,
        1,
        '%s - "WebSocket %s" [accepted]',
        ("203.0.113.5:4000", "/sync?generation=1&ticket=trs_abc"),
        None,
    )
    assert AccessLogRedactor().filter(record)
    assert (
        record.getMessage()
        == '203.0.113.5:4000 - "WebSocket /sync?generation=1&ticket=***" [accepted]'
    )


def test_outgoing_addresses_are_not_logged() -> None:
    """The HTTP client writes the full address of each request at INFO: a webhook's or a
    push endpoint's holds its secret."""
    root = logging.getLogger()
    clients = [logging.getLogger(name) for name in ("httpx", "httpcore")]
    saved = (root.handlers[:], root.level, [logger.level for logger in clients])
    try:
        trameo_logging.configure_logging("DEBUG")
        assert not any(logger.isEnabledFor(logging.INFO) for logger in clients)
        assert all(logger.isEnabledFor(logging.WARNING) for logger in clients)
    finally:
        root.handlers[:] = saved[0]
        root.setLevel(saved[1])
        for logger, level in zip(clients, saved[2], strict=True):
            logger.setLevel(level)
