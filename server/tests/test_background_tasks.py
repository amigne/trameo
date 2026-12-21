"""The debouncer of the projections and the periodic task of the background loops (#565)."""

import asyncio
import logging

import pytest

from trameo.core.debounce import Debouncer
from trameo.core.periodic import PeriodicTask


async def test_a_burst_is_one_piece_of_work_with_the_latest_value() -> None:
    seen: list[tuple[str, int]] = []

    async def work(key: str, value: int) -> None:
        seen.append((key, value))

    debouncer = Debouncer[str, int](work, 0.01)
    for value in range(5):
        debouncer.put("a", value)
    debouncer.put("b", 9)
    debouncer.put_if_absent("b", 0)  # a value already waits: it is kept
    assert debouncer.scheduled("a")
    await debouncer.flush()
    assert sorted(seen) == [("a", 4), ("b", 9)]
    assert not debouncer.scheduled("a")
    debouncer.put_if_absent("c", 1)
    await debouncer.flush()
    assert seen[-1] == ("c", 1)


async def test_a_change_during_the_work_is_worked_on_again() -> None:
    seen: list[int] = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def work(key: str, value: int) -> None:
        seen.append(value)
        started.set()
        await release.wait()

    debouncer = Debouncer[str, int](work, 0)
    debouncer.put("a", 1)
    await started.wait()
    debouncer.put("a", 2)  # #282: not lost while the first value is worked on
    release.set()
    await debouncer.flush()
    assert seen == [1, 2]


async def test_failures_are_logged_and_then_runs_outside_the_pending_work(
    caplog: pytest.LogCaptureFixture,
) -> None:
    pending_in_then: list[bool] = []

    async def work(key: str, value: int) -> bool:
        if value < 0:
            raise ValueError(value)
        return value > 0

    async def then(key: str) -> None:
        pending_in_then.append(debouncer.scheduled(key))
        await debouncer.flush()  # does not wait for itself

    delays = iter([0.0, 0.0, 0.0])
    debouncer = Debouncer[str, int](work, lambda: next(delays), then)
    with caplog.at_level(logging.ERROR):
        debouncer.put("bad", -1)
        await debouncer.flush()
    assert "debounced work for 'bad' failed" in caplog.text
    debouncer.put("zero", 0)
    await debouncer.flush()
    debouncer.put("one", 1)
    await debouncer.flush()
    await asyncio.sleep(0)
    assert pending_in_then == [False]


async def test_the_periodic_task_goes_on_after_a_failure_and_can_be_woken(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[int] = []
    ticked = asyncio.Event()

    async def tick() -> None:
        calls.append(len(calls))
        ticked.set()
        if len(calls) == 1:
            raise RuntimeError("first")

    task = PeriodicTask(tick, 3600, logger=logging.getLogger("test"), failure="tick failed")
    with caplog.at_level(logging.ERROR):
        task.start()
        task.start()  # once only
        await asyncio.wait_for(ticked.wait(), 1)
        ticked.clear()
        task.wake()  # before the hour
        await asyncio.wait_for(ticked.wait(), 1)
    await task.stop()
    await task.stop()
    assert calls == [0, 1]
    assert "tick failed" in caplog.text


async def test_wait_first_waits_for_a_wake() -> None:
    calls: list[int] = []

    async def tick() -> None:
        calls.append(1)

    task = PeriodicTask(
        tick, 3600, logger=logging.getLogger("test"), failure="failed", wait_first=True
    )
    task.start()
    await asyncio.sleep(0.02)
    assert calls == []
    task.wake()
    for _ in range(50):
        if calls:
            break
        await asyncio.sleep(0.01)
    await task.stop()
    assert calls == [1]
