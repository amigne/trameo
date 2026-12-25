"""When the time triggers fire (#248): schedules (every day, week, month, or a cron
expression) and dates reached (a date property of a page, shifted by some days).

Pure functions, in a time zone: the latest occurrence of a schedule up to a moment, and
the moment a date value fires. Also meant for the review reminders (#113).
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import CroniterError, croniter  # type: ignore[import-untyped]

EVERY = ("day", "week", "month", "cron")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
WHEN = ("on", "before", "after")
DEFAULT_TIME = time(9, 0)
TIME = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
MAX_DAYS = 3650


class ScheduleError(ValueError):
    """A setting does not describe a schedule; the message says which."""


def zone_of(config: Mapping[str, Any], default: str) -> ZoneInfo:
    for name in (config.get("time_zone"), default, "UTC"):
        if isinstance(name, str) and name:
            try:
                return ZoneInfo(name)
            except ZoneInfoNotFoundError, ValueError, OSError:
                continue
    return ZoneInfo("UTC")  # pragma: no cover - UTC always exists


def time_of(config: Mapping[str, Any]) -> time:
    raw = config.get("time")
    if raw in (None, ""):
        return DEFAULT_TIME
    match = TIME.match(str(raw).strip())
    if match is None:
        raise ScheduleError("time: HH:MM")
    return time(int(match.group(1)), int(match.group(2)))


def _at(day: date, moment: time, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, moment, tzinfo=zone)


def latest_occurrence(config: Mapping[str, Any], now: datetime, zone: ZoneInfo) -> datetime:
    """The schedule's last occurrence at or before `now` (aware, in `zone`)."""
    local = now.astimezone(zone)
    every = config.get("every") or "day"
    if every == "cron":
        expression = str(config.get("cron") or "").strip()
        if not croniter.is_valid(expression) or len(expression.split()) != 5:
            raise ScheduleError("cron: five fields, such as “0 9 * * 1-5”")
        try:
            found: datetime = croniter(expression, local + timedelta(seconds=1)).get_prev(datetime)
        except (CroniterError, ValueError, OverflowError) as exc:
            raise ScheduleError("cron: a day that never comes") from exc
        return found.astimezone(zone)
    at = time_of(config)
    if every == "day":
        candidate = _at(local.date(), at, zone)
        return candidate if candidate <= local else _at(local.date() - timedelta(days=1), at, zone)
    if every == "week":
        weekday = config.get("weekday") or "monday"
        if weekday not in WEEKDAYS:
            raise ScheduleError("weekday")
        back = (local.weekday() - WEEKDAYS.index(weekday)) % 7
        candidate = _at(local.date() - timedelta(days=back), at, zone)
        return candidate if candidate <= local else candidate - timedelta(days=7)
    if every == "month":
        wanted = config.get("day") or 1
        if not isinstance(wanted, int | float) or not 1 <= int(wanted) <= 31:
            raise ScheduleError("day: 1 to 31")
        year, month = local.year, local.month
        for _ in range(2):
            # A month without that day: its last day.
            day = min(int(wanted), calendar.monthrange(year, month)[1])
            candidate = _at(date(year, month, day), at, zone)
            if candidate <= local:
                return candidate
            year, month = (year, month - 1) if month > 1 else (year - 1, 12)
        raise AssertionError("unreachable")  # pragma: no cover
    raise ScheduleError("every")


def date_start(value: Any) -> tuple[date, time | None] | None:
    """The start of a date property's value: its day, and its time when it has one."""
    start = value.get("start") if isinstance(value, Mapping) else value
    if not isinstance(start, str) or not start:
        return None
    try:
        if "T" in start:
            moment = datetime.fromisoformat(start.removesuffix("Z"))
            return moment.date(), moment.time().replace(second=0, microsecond=0)
        return date.fromisoformat(start), None
    except ValueError:
        return None


def date_moment(value: Any, config: Mapping[str, Any], zone: ZoneInfo) -> datetime | None:
    """When a date value fires: its day shifted by `days` (`before` or `after`), at the
    trigger's time, else at the value's own time, else at 9:00."""
    found = date_start(value)
    if found is None:
        return None
    day, own = found
    raw_days = config.get("days") or 0
    days = int(raw_days) if isinstance(raw_days, int | float) else 0
    days = max(0, min(days, MAX_DAYS))
    when = config.get("when") or "on"
    try:
        if when == "before":
            day -= timedelta(days=days)
        elif when == "after":
            day += timedelta(days=days)
    except OverflowError:
        return None  # beyond the calendar: never
    at = time_of(config) if config.get("time") not in (None, "") else (own or DEFAULT_TIME)
    return _at(day, at, zone)
