"""`flush` ends when a background task has just finished (#486)."""

import asyncio
import signal
from typing import Any

import pytest
from fastapi import FastAPI

pytestmark = pytest.mark.db


class Spinning(Exception):
    pass


def _alarm(_signum: int, _frame: Any) -> None:
    raise Spinning


async def test_flush_does_not_spin_on_a_finished_background_task(app: FastAPI) -> None:
    services = app.state.services
    previous = signal.signal(signal.SIGALRM, _alarm)
    try:
        for projector in (services.indexer, services.link_projector):
            await projector.flush()

            async def nothing() -> None:
                return None

            task = asyncio.create_task(nothing())
            projector._background.add(task)
            task.add_done_callback(projector._background.discard)
            await asyncio.sleep(0)  # done, still in the set until its callback runs
            assert task.done()
            assert task in projector._background
            # A spinning flush never gives the loop a turn: only a signal stops it.
            signal.alarm(5)
            try:
                await projector.flush()
            finally:
                signal.alarm(0)
            assert task not in projector._background
    finally:
        signal.signal(signal.SIGALRM, previous)
