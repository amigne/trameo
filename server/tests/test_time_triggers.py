"""Time triggers of automations (#248): when schedules and dates fire, and the loop that
starts their runs once, even after an outage."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text
from sqlalchemy import text

from tests.conftest import MakeAccount
from trameo.api.time_triggers import TimeTriggers
from trameo.automations import Draft, Limits
from trameo.automations.schedules import (
    ScheduleError,
    date_moment,
    latest_occurrence,
    zone_of,
)
from trameo.documents.properties import PROPERTIES
from trameo.documents.tree import PAGES

PARIS = ZoneInfo("Europe/Paris")


def _paris(*args: int) -> datetime:
    return datetime(*args, tzinfo=PARIS)  # type: ignore[misc]


@pytest.mark.parametrize(
    ("config", "now", "expected"),
    [
        ({"every": "day", "time": "09:00"}, _paris(2026, 12, 14, 10), _paris(2026, 12, 14, 9)),
        ({"every": "day", "time": "09:00"}, _paris(2026, 12, 14, 8), _paris(2026, 12, 13, 9)),
        ({"every": "day"}, _paris(2026, 12, 14, 9), _paris(2026, 12, 14, 9)),
        # Monday 2026-12-14; Friday's at 17:30.
        (
            {"every": "week", "weekday": "friday", "time": "17:30"},
            _paris(2026, 12, 14, 10),
            _paris(2026, 12, 11, 17, 30),
        ),
        (
            {"every": "week", "weekday": "monday", "time": "08:00"},
            _paris(2026, 12, 14, 10),
            _paris(2026, 12, 14, 8),
        ),
        # The 31st, in a month of 30 days: its last day.
        ({"every": "month", "day": 31}, _paris(2026, 11, 30, 10), _paris(2026, 11, 30, 9)),
        ({"every": "month", "day": 15}, _paris(2026, 12, 14, 10), _paris(2026, 11, 15, 9)),
        ({"every": "month", "day": 1}, _paris(2026, 1, 1, 8), _paris(2025, 12, 1, 9)),
        (
            {"every": "cron", "cron": "30 7 * * 1-5"},
            _paris(2026, 12, 13, 12),
            _paris(2026, 12, 11, 7, 30),
        ),
        ({"every": "cron", "cron": "0 9 * * *"}, _paris(2026, 12, 14, 9), _paris(2026, 12, 14, 9)),
    ],
)
def test_latest_occurrence(config: dict[str, Any], now: datetime, expected: datetime) -> None:
    assert latest_occurrence(config, now, PARIS) == expected


def test_time_zones() -> None:
    # 9:00 in Paris is 8:00 UTC in winter.
    now = datetime(2026, 12, 14, 8, 30, tzinfo=UTC)
    found = latest_occurrence({"every": "day"}, now, PARIS)
    assert found.astimezone(UTC) == datetime(2026, 12, 14, 8, tzinfo=UTC)
    assert zone_of({"time_zone": "Nowhere/City"}, "Europe/Paris") == PARIS
    assert zone_of({}, "bad") == ZoneInfo("UTC")


@pytest.mark.parametrize(
    "config",
    [
        {"every": "day", "time": "25:00"},
        {"every": "week", "weekday": "someday"},
        {"every": "month", "day": 32},
        {"every": "cron", "cron": "every day"},
        {"every": "cron", "cron": "0 9 * * * *"},
        {"every": "hour"},
    ],
)
def test_invalid_schedules(config: dict[str, Any]) -> None:
    with pytest.raises(ScheduleError):
        latest_occurrence(config, _paris(2026, 12, 14, 10), PARIS)


def test_date_moment() -> None:
    day = {"start": "2026-12-20"}
    assert date_moment(day, {}, PARIS) == _paris(2026, 12, 20, 9)
    assert date_moment(day, {"when": "before", "days": 2, "time": "18:00"}, PARIS) == _paris(
        2026, 12, 18, 18
    )
    assert date_moment(day, {"when": "after", "days": 1}, PARIS) == _paris(2026, 12, 21, 9)
    # A date with a time keeps it, unless the trigger sets one.
    timed = {"start": "2026-12-20T14:15"}
    assert date_moment(timed, {}, PARIS) == _paris(2026, 12, 20, 14, 15)
    assert date_moment(timed, {"time": "08:00"}, PARIS) == _paris(2026, 12, 20, 8)
    assert date_moment({"start": ""}, {}, PARIS) is None
    assert date_moment("nonsense", {}, PARIS) is None


pytestmark = pytest.mark.db


async def _apply(services: Any, doc_id: str, change: Any) -> None:
    source = await services.load_doc(doc_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    before = doc.get_state()
    with doc.transaction():
        change(doc)
    await services.hub.apply_server_update(doc_id, doc.get_update(before), None)


def _utc_config(**config: Any) -> dict[str, Any]:
    return {"time_zone": "UTC", **config}


async def _runs(services: Any, automation_id: UUID) -> list[Any]:
    return list(await services.automations.runs(automation_id))


async def test_a_schedule_runs_once_per_occurrence(app: FastAPI, make_account: MakeAccount) -> None:
    services = app.state.services
    owner = await make_account()
    start = datetime.now(UTC)
    at = start + timedelta(hours=1)
    automation = await services.automations.create(
        UUID(owner.workspace_id),
        UUID(owner.user_id),
        Draft(
            name="Weekly",
            trigger={
                "type": "core.schedule",
                "config": _utc_config(
                    every="week",
                    weekday=at.strftime("%A").lower(),
                    time=at.strftime("%H:%M"),
                ),
            },
            steps=[],
        ),
    )
    triggers = TimeTriggers(services)

    async def count(now: datetime) -> int:
        await triggers.fire(now)
        return len(await _runs(services, automation.id))

    # Last week's occurrence is before the automation existed.
    assert await count(start) == 0
    assert await count(at + timedelta(minutes=5)) == 1
    assert await count(at + timedelta(minutes=6)) == 1
    # Three weeks without the server: the missed schedule runs once.
    assert await count(at + timedelta(weeks=3, minutes=5)) == 2
    assert await count(at + timedelta(weeks=3, minutes=6)) == 2
    runs = await _runs(services, automation.id)
    assert len(runs) == 2
    # No person behind it: the author's rights.
    assert all(r.triggered_by is None and str(r.acting_id) == owner.user_id for r in runs)
    await services.automations.run_due()


async def test_a_date_reached_fires_once_and_again_when_moved(
    app: FastAPI, make_account: MakeAccount
) -> None:
    services = app.state.services
    owner = await make_account()
    prop, page = str(uuid4()), uuid4()
    start = datetime.now(UTC)
    at = start + timedelta(hours=1)
    due = at.date() + timedelta(days=1)

    def setup(doc: Doc[Any]) -> None:
        doc.get(PROPERTIES, type=Map)[prop] = Map({"name": "Due", "type": "date", "order": "a0"})
        doc.get(PAGES, type=Map)[str(page)] = Map(
            {
                "kind": "page",
                "parent": None,
                "order": "a0",
                "title": Text("Report"),
                "trashedAt": None,
                f"prop:{prop}": {"start": due.isoformat()},
            }
        )

    await _apply(services, owner.root_doc_id, setup)
    automation = await services.automations.create(
        UUID(owner.workspace_id),
        UUID(owner.user_id),
        Draft(
            name="Due tomorrow",
            trigger={
                "type": "core.date_reached",
                "config": _utc_config(
                    property=prop, when="before", days=1, time=at.strftime("%H:%M")
                ),
            },
            steps=[],
        ),
    )
    triggers = TimeTriggers(services)

    async def count(now: datetime) -> int:
        await triggers.fire(now)
        return len(await _runs(services, automation.id))

    assert await count(start) == 0
    assert await count(at + timedelta(minutes=5)) == 1
    assert await count(at + timedelta(minutes=6)) == 1
    [run] = await _runs(services, automation.id)
    async with services.engine.connect() as conn:
        variables = (
            await conn.execute(
                text("SELECT variables FROM automation_runs WHERE id = :id"), {"id": run.id}
            )
        ).scalar_one()
    trigger = variables["trigger"]
    assert (trigger["page_id"], trigger["title"], trigger["property"]) == (
        str(page),
        "Report",
        "Due",
    )
    assert trigger["date"]["start"] == due.isoformat()

    def move(doc: Doc[Any]) -> None:
        entry = doc.get(PAGES, type=Map)[str(page)]
        entry[f"prop:{prop}"] = {"start": (due + timedelta(days=1)).isoformat()}

    await _apply(services, owner.root_doc_id, move)
    assert await count(at + timedelta(days=1, minutes=5)) == 2
    # Long past: nothing more.
    assert await count(at + timedelta(days=30)) == 2


async def test_dates_above_the_rate_wait(
    app: FastAPI, make_account: MakeAccount, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each row runs once, the oldest date first, within the limits, however long it takes
    and even after a restart (#906)."""
    services = app.state.services
    automations = services.automations
    monkeypatch.setattr(
        automations, "limits", Limits(per_minute=2, per_day=3, refused_to_suspend=1)
    )
    owner = await make_account()
    prop, pages = str(uuid4()), [uuid4() for _ in range(8)]
    start = datetime.now(UTC)
    at = (start + timedelta(hours=1)).replace(second=0, microsecond=0)

    def setup(doc: Doc[Any]) -> None:
        doc.get(PROPERTIES, type=Map)[prop] = Map({"name": "Due", "type": "date", "order": "a0"})
        for i, page in enumerate(pages):
            moment = at + timedelta(minutes=i)
            doc.get(PAGES, type=Map)[str(page)] = Map(
                {
                    "kind": "page",
                    "parent": None,
                    "order": f"a{i}",
                    "title": Text(f"Report {i}"),
                    "trashedAt": None,
                    f"prop:{prop}": {"start": moment.strftime("%Y-%m-%dT%H:%MZ")},
                }
            )

    await _apply(services, owner.root_doc_id, setup)

    async def automation(name: str) -> UUID:
        created = await automations.create(
            UUID(owner.workspace_id),
            UUID(owner.user_id),
            Draft(
                name=name,
                trigger={"type": "core.date_reached", "config": _utc_config(property=prop)},
                steps=[],
            ),
        )
        return UUID(str(created.id))

    first, second = await automation("First"), await automation("Second")

    async def ran(automation_id: UUID, now: datetime) -> list[str]:
        monkeypatch.setattr(automations, "now", lambda: now)
        await TimeTriggers(services).fire(now)  # a new one each time: a restart
        runs = await _runs(services, automation_id)
        assert all(r.state != "refused" for r in runs)
        async with services.engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT variables->'trigger'->>'title' FROM automation_runs"
                    " WHERE automation_id = :id ORDER BY created_at, id"
                ),
                {"id": automation_id},
            )
            return [str(title) for title in rows.scalars()]

    def reports(*numbers: int) -> list[str]:
        return [f"Report {n}" for n in numbers]

    now = at + timedelta(minutes=10)
    assert await ran(first, now) == reports(0, 1)
    assert await ran(second, now) == reports(0, 1)
    assert {first, second} <= (await automations.waiting_dates()).keys()
    await automations.pause(second)
    assert await ran(first, now + timedelta(seconds=30)) == reports(0, 1)
    assert await ran(first, now + timedelta(minutes=2)) == reports(0, 1, 2)
    # The daily limit is reached, for longer than dates are usually looked at.
    assert await ran(first, now + timedelta(minutes=4)) == reports(0, 1, 2)
    assert await ran(first, now + timedelta(days=1, minutes=5)) == reports(0, 1, 2, 3, 4)

    def change(doc: Doc[Any]) -> None:
        entries = doc.get(PAGES, type=Map)
        entries[str(pages[5])][f"prop:{prop}"] = {"start": "2099-01-01"}
        entries[str(pages[6])]["trashedAt"] = 1.0

    await _apply(services, owner.root_doc_id, change)
    assert await ran(first, now + timedelta(days=4)) == reports(0, 1, 2, 3, 4, 7)
    assert (await automations.get(first)).state == "active"
    assert first not in await automations.waiting_dates()
    # What waited before the pause does not start any more.
    await automations.resume(second)
    assert await ran(second, now + timedelta(days=5)) == reports(0, 1)


def test_dates_without_value() -> None:
    assert date_moment(None, {}, PARIS) is None
    assert date_moment({"start": "2026-02-30"}, {}, PARIS) is None
    assert date_moment({"start": date(2026, 1, 1).isoformat()}, {"time": "07:05"}, PARIS) == (
        datetime.combine(date(2026, 1, 1), time(7, 5), tzinfo=PARIS)
    )
