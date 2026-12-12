"""Secrets kept out of the logs (#288)."""

import io
import json
import logging

import pytest

from trameo.core import logging as trameo_logging
from trameo.core.logging import AccessLogRedactor, redact_target


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("/api/v1/invitations/token/abcDEF_123-x", "/api/v1/invitations/token/***"),
        ("/api/v1/invitations/token/abc/accept", "/api/v1/invitations/token/***/accept"),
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


def test_access_log_line_holds_no_invitation_token(monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.StringIO()
    monkeypatch.setattr(trameo_logging.sys, "stdout", stream)
    root = logging.getLogger()
    access = logging.getLogger("uvicorn.access")
    saved = (root.handlers[:], root.level, access.filters[:])
    try:
        trameo_logging.configure_logging("INFO")
        trameo_logging.configure_logging("INFO")  # once more: one filter only
        assert sum(isinstance(f, AccessLogRedactor) for f in access.filters) == 1
        access.info(
            '%s - "%s %s HTTP/%s" %d',
            "203.0.113.5:4000",
            "GET",
            "/api/v1/invitations/token/s3cr3t-T0ken",
            "1.1",
            200,
        )
    finally:
        root.handlers[:], access.filters[:] = saved[0], saved[2]
        root.setLevel(saved[1])
    line = json.loads(stream.getvalue().strip().splitlines()[-1])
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
