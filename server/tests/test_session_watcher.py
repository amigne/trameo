"""The sync session watcher keeps checking when a check fails (#237)."""

import asyncio

import pytest

from trameo.api import sync as sync_api


class _Peer:
    def __init__(self) -> None:
        self.active = False
        self.closed_with: str | None = None

    def close(self) -> None:
        self.closed_with = "rights_changed"

    def close_unauthorized(self) -> None:
        self.closed_with = "unauthorized"


class _FlakyIdentity:
    def __init__(self, results: list[object]) -> None:
        self.results = results
        self.calls = 0

    async def resolve_session(self, token: str, *, touch: bool = True) -> object:
        result = self.results[self.calls]
        self.calls += 1
        if isinstance(result, Exception):
            raise result
        return result


async def test_session_watcher_survives_a_failing_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#237: an error is retried; the next check still closes an ended session."""
    monkeypatch.setattr(sync_api, "SESSION_CHECK_SECONDS", 0.01)
    identity = _FlakyIdentity([ConnectionError("database unreachable"), None])
    peer = _Peer()
    await asyncio.wait_for(sync_api.watch_session(identity, "token", peer), timeout=5)  # type: ignore[arg-type]
    assert identity.calls == 2
    assert peer.closed_with == "unauthorized"


async def test_session_watcher_closes_after_repeated_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#237: never left open without checks; the client reconnects and is checked again."""
    monkeypatch.setattr(sync_api, "SESSION_CHECK_SECONDS", 0.01)
    identity = _FlakyIdentity([ConnectionError("down")] * sync_api.MAX_FAILED_SESSION_CHECKS)
    peer = _Peer()
    await asyncio.wait_for(sync_api.watch_session(identity, "token", peer), timeout=5)  # type: ignore[arg-type]
    assert peer.closed_with == "rights_changed"
