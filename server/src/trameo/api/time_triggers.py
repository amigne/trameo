"""Time triggers of automations (#248, ADR 0044): schedules and dates reached.

Checked every half minute in the API process, next to the runner. Each occurrence starts
a run with a key of its own (`schedule:<moment>`, `date:<page>:<moment>`): checked again,
or by another process, it starts nothing more. Only the latest occurrence of a schedule
is considered, so a schedule missed while the server was down runs once when it is back.
Occurrences before the automation was last changed are ignored; a date fires up to
`GRACE` after its moment (a short outage), not for dates long past. When many dates are
reached at once, those above the rate of the automation wait, the oldest first; the
earliest one is kept in the database, so that `GRACE` does not drop them (#906).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pycrdt import Map

from trameo.automations import DATE_REACHED, SCHEDULE, AutomationInfo, OverRate
from trameo.automations.schedules import (
    ScheduleError,
    date_moment,
    latest_occurrence,
    zone_of,
)
from trameo.core.pause import Pause
from trameo.core.periodic import PeriodicTask
from trameo.documents.properties import ValueReader, database_columns, page_values
from trameo.documents.tree import PageNode, ancestors_of, read_tree
from trameo.workspaces.service import root_doc_id

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

logger = logging.getLogger(__name__)

POLL = 30.0
GRACE = timedelta(days=2)


@dataclass(frozen=True, slots=True)
class _Due:
    """A date reached: the moment, the key of its run and the data of the trigger."""

    moment: datetime
    key: str
    data: dict[str, Any]


def _matches(wanted: str, prop_id: str, name: str) -> bool:
    return wanted == prop_id or wanted.strip().casefold() == name.strip().casefold()


class TimeTriggers:
    def __init__(self, services: Services, poll: float = POLL) -> None:
        self.services = services
        self._periodic = PeriodicTask(
            self._tick, poll, logger=logger, failure="automations: the time triggers failed"
        )
        self._zone = services.settings.time_zone

    def start(self) -> None:
        self._periodic.start()

    async def stop(self) -> None:
        await self._periodic.stop()

    async def _tick(self) -> None:
        await self.fire(datetime.now(UTC))

    async def fire(self, now: datetime) -> int:
        """Starts the runs due at `now`; returns how many."""
        automations = await self.services.automations.active_with((SCHEDULE, DATE_REACHED))
        started = 0
        dated: dict[UUID, list[AutomationInfo]] = {}
        for automation in automations:
            if automation.trigger.get("type") == SCHEDULE:
                try:
                    started += await self._schedule(automation, now)
                except Exception:
                    logger.exception("automation %s: its schedule failed", automation.id)
            else:
                dated.setdefault(automation.workspace_id, []).append(automation)
        waiting = await self.services.automations.waiting_dates()
        for automation_id in waiting.keys() - {a.id for group in dated.values() for a in group}:
            # Paused, changed to another trigger or deleted: its dates do not wait any more.
            await self.services.automations.set_waiting_date(automation_id, None)
        for workspace_id, group in dated.items():
            try:
                started += await self._dates(workspace_id, group, waiting, now)
            except Exception:
                logger.exception("automations: dates of workspace %s", workspace_id)
        return started

    async def _start(self, automation: AutomationInfo, data: dict[str, Any], key: str) -> int:
        run = await self.services.automations.start(automation.id, data, key=key)
        return 1 if run is not None else 0

    async def _schedule(self, automation: AutomationInfo, now: datetime) -> int:
        config = dict(automation.trigger.get("config") or {})
        zone = zone_of(config, self._zone)
        try:
            moment = latest_occurrence(config, now, zone)
        except ScheduleError as exc:
            logger.warning("automation %s: schedule not valid (%s)", automation.id, exc)
            return 0
        if moment <= automation.updated_at:
            return 0
        stamp = moment.isoformat()
        return await self._start(automation, {"scheduled_at": stamp}, f"schedule:{stamp}")

    async def _dates(
        self,
        workspace_id: UUID,
        automations: list[AutomationInfo],
        waiting: dict[UUID, datetime],
        now: datetime,
    ) -> int:
        root = await self.services.load_doc(root_doc_id(workspace_id))
        nodes = {node.id: node for node in read_tree(root)}
        live = {
            node_id
            for node_id, node in nodes.items()
            if node.trashed_at_ms is None and not node.template and node.kind != "folder"
        }
        # Pages carry their values in the root document, rows in their database's.
        docs = [root]
        databases = [
            node.id
            for node in nodes.values()
            if node.kind == "database" and node.trashed_at_ms is None
        ]
        # Named by the root document: only the workspace's own databases (#480).
        owners = await self.services.documents.claim_pages(databases, workspace_id)
        for database_id in databases:
            if owners.get(database_id) == workspace_id:
                docs.append(await self.services.load_doc(str(database_id)))
        due: dict[UUID, list[_Due]] = {}
        for doc in docs:
            entries = doc.get("pages", type=Map)
            reader = ValueReader(database_columns(doc))
            pause = Pause()
            for key in list(entries.keys()):
                try:
                    page_id = UUID(key)
                except ValueError:
                    continue
                if page_id not in live:
                    continue
                await pause()
                values = page_values(doc, page_id, reader=reader)
                if not values:
                    continue
                for automation in automations:
                    await pause()
                    since = waiting.get(automation.id)
                    found = self._due(automation, nodes, page_id, values, now, since)
                    if found is not None:
                        due.setdefault(automation.id, []).append(found)
        started = 0
        for automation in automations:
            try:
                started += await self._start_due(
                    automation, due.get(automation.id, []), waiting.get(automation.id)
                )
            except Exception:
                logger.exception("automation %s: its dates failed", automation.id)
        return started

    async def _start_due(
        self, automation: AutomationInfo, due: list[_Due], since: datetime | None
    ) -> int:
        """Starts the runs of these dates, the oldest first, as far as the rate allows; the
        others wait for the next checks."""
        service = self.services.automations
        # Those already started must not count as waiting.
        used = await service.keys_used(automation.id, [d.key for d in due]) if due else set()
        started = 0
        left: datetime | None = None
        for item in sorted(due, key=lambda d: (d.moment, d.key)):
            if item.key in used:
                continue
            try:
                run = await service.start(automation.id, item.data, key=item.key, wait=True)
            except OverRate:
                left = item.moment
                break
            started += run is not None
        if left != since:
            await service.set_waiting_date(automation.id, left)
        return started

    def _due(
        self,
        automation: AutomationInfo,
        nodes: dict[UUID, PageNode],
        page_id: UUID,
        values: list[Any],
        now: datetime,
        since: datetime | None,
    ) -> _Due | None:
        """The date of this page the automation waits for, once reached. `since`: the earliest
        date that waits for the rate."""
        config = dict(automation.trigger.get("config") or {})
        wanted = str(config.get("property") or "")
        folder = str(config.get("folder") or "")
        if not wanted:
            return None
        found = next(
            ((prop, value) for prop, value in values if _matches(wanted, prop.id, prop.name)),
            None,
        )
        if found is None or found[0].type != "date":
            return None
        if folder and folder not in {str(a) for a in ancestors_of(nodes, page_id)}:
            return None
        prop, value = found
        try:
            moment = date_moment(value, config, zone_of(config, self._zone))
        except ScheduleError:
            return None
        oldest = now - GRACE if since is None else min(now - GRACE, since)
        if moment is None or not (automation.updated_at < moment <= now and moment >= oldest):
            return None
        data = {
            "page_id": str(page_id),
            "title": nodes[page_id].title,
            "property": prop.name,
            "date": value,
        }
        return _Due(moment, f"date:{page_id}:{moment.isoformat()}", data)
