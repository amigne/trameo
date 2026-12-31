"""Public service of the automations module (ADR 0044): definitions, runs, guards.

The module imports no other business module: it reaches rights, pages and notifications
through the interfaces given by the composition root (`Rights`, `Writer`, `Notifier`).
"""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import logging
import math
import secrets
import time as clock_time
from collections.abc import Awaitable, Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy import Text, and_, case, cast, delete, func, select, text, update
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from trameo.automations.models import (
    Automation,
    AutomationButton,
    AutomationCursor,
    AutomationHold,
    AutomationManager,
    AutomationRun,
)
from trameo.automations.module_context import StepContext
from trameo.automations.registry import (
    CORE,
    SECRET,
    Action,
    DefinitionError,
    Registry,
    StepError,
    secret_paths,
)
from trameo.automations.variables import (
    MAX_KEPT,
    MAX_VARIABLES,
    TooLong,
    kept,
    kept_part,
    resolve,
    size,
)
from trameo.core.actor import Acting
from trameo.core.crypto import KeyBox, Sealed, Unreadable
from trameo.core.errors import unexpected
from trameo.core.notify import Event, Notifier

logger = logging.getLogger(__name__)

FAILED = "automations.failed"
SUSPENDED = "automations.suspended"
NOTIFY = "automations.notify"

OfflineMode = Literal["online", "partial"]
INSTANCE = "instance"
LEASE = timedelta(minutes=10)
# Runs advanced at the same time, at most one per workspace and per person they act for.
PARALLEL_RUNS = 8
# While runs are being advanced, how often the others are looked at again, in seconds.
LOOK_AGAIN = 1.0
# Times a run left halfway (the server stopped) is taken again before it is ended.
MAX_RESUMED = 3
# Characters of the trigger and steps of an automation, written as JSON.
MAX_DEFINITION = 500_000
# What a step says of its outputs, kept however long they are: written by a local model.
MARKS = ("local_only",)
# Names of the cursors of the dates reached that wait for the rate: `dates:<automation>`.
WAITING_PREFIX = "dates:"


def carries(variables: Mapping[str, Any], mark: str) -> bool:
    """Whether a run holds what a mark says: one of its steps, or the run that triggered it."""
    steps = variables.get("steps")
    return variables.get(mark) is True or any(
        isinstance(step, Mapping) and step.get(mark) is True
        for step in (steps.values() if isinstance(steps, Mapping) else ())
    )


# Automations of a workspace: each change of a page looks at all of them.
MAX_AUTOMATIONS = 500
FINISHED = ("succeeded", "failed", "stopped", "refused")
# Secrets of incoming webhook URLs (#215).
HOOK_PREFIX = "th_"


def hook_hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class Limits:
    """Guards; instance settings (`TRAMEO_AUTOMATION_*`)."""

    max_depth: int = 5
    per_minute: int = 60
    per_day: int = 1000
    refused_to_suspend: int = 10
    retries: tuple[float, ...] = (10, 60, 300)
    failures_to_suspend: int = 5
    max_seconds: float = 300
    retention_days: int = 90


# How far an account may manage the automations of a workspace: all of them (its owners), or
# only those it is the author of (a member granted "Manage automations", #211).
Scope = Literal["all", "own"]


class Rights(Protocol):
    async def manages(self, user_id: UUID, workspace_id: UUID) -> bool:
        """Whether the account may manage the workspace's automations (role `manage`)."""
        ...

    async def can(
        self, user_id: UUID, page_id: UUID, action: str, workspace_id: UUID | None = None
    ) -> bool:
        """Whether the account may read or write the page (`action`: read, write); with
        `workspace_id`, only a page of that workspace."""
        ...

    async def allows(self, user_id: UUID, workspace_id: UUID, action: str) -> bool:
        """Whether the account's role on the workspace allows `action` (read, write…)."""
        ...

    async def workspace_of(self, page_id: UUID) -> UUID | None:
        """The workspace of a page; None for an unknown page."""
        ...

    async def members(self, workspace_id: UUID) -> list[UUID]: ...

    async def managers(self, workspace_id: UUID) -> list[UUID]:
        """The accounts that manage the workspace (its owners)."""
        ...


class PageOrigins(Protocol):
    async def created_by(self, workspace_id: UUID, page_id: UUID, user_id: UUID) -> bool | None:
        """Whether the account created the page in the workspace; None while the server
        does not know the page yet (created on a device, still on its way)."""
        ...


class Writer(Protocol):
    async def write(
        self, doc_id: str, update: bytes, acting: Acting, item: UUID | None = None
    ) -> None:
        """Applies a change to a document for an automation's run (history, sync). `item`:
        the entry it changes in a tree, to fail when it is gone."""
        ...


class NotFound(LookupError):
    pass


class Refused(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class OverRate(Exception):
    """The automation has reached its rate for now; the run can be started later."""


@dataclass(slots=True)
class Draft:
    name: str
    trigger: dict[str, Any]
    steps: list[Any]
    description: str = ""
    offline_mode: OfflineMode = "online"


@dataclass(frozen=True, slots=True)
class AutomationInfo:
    id: UUID
    workspace_id: UUID
    name: str
    description: str
    trigger: dict[str, Any]
    steps: list[Any]
    offline_mode: str
    author_id: UUID
    state: str
    suspended_reason: str | None
    consecutive_failures: int
    created_at: datetime
    updated_at: datetime
    # Whether it has an incoming webhook URL (#215).
    has_hook: bool = False

    @property
    def revision(self) -> str:
        """Changes with what the editor saves, and only with it (#920): pausing it or giving
        it a new URL leaves the revision as it is, unlike `updated_at`."""
        definition = [self.name, self.description, self.trigger, self.steps, self.offline_mode]
        return hashlib.sha256(json.dumps(definition, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class RunInfo:
    id: UUID
    automation_id: UUID
    workspace_id: UUID
    trigger_type: str
    triggered_by: UUID | None
    acting_id: UUID
    device: str | None
    depth: int
    parent_run_id: UUID | None
    state: str
    reason: str | None
    log: list[Any]
    error: str | None
    spent_ms: int
    due_at: datetime | None
    created_at: datetime
    finished_at: datetime | None


@dataclass(slots=True)
class Context:
    """What an action or a condition receives."""

    service: AutomationService
    run_id: UUID
    automation_id: UUID
    automation_name: str
    author_id: UUID
    workspace_id: UUID
    acting_id: UUID
    triggered_by: UUID | None
    depth: int
    now: datetime
    variables: dict[str, Any] = field(default_factory=dict)

    @property
    def acting(self) -> Acting:
        return Acting(self.acting_id, self.automation_id, self.run_id, self.depth)

    async def require_page(
        self, page_id: UUID, action: str = "write", *, hidden: bool = False
    ) -> None:
        """A permanent failure when the page is not in the automation's workspace (#543), or
        when the acting account may not read or write it. `hidden`: one message for both,
        so that a module does not learn which pages exist elsewhere."""
        rights = self.service.rights
        if await rights.workspace_of(page_id) != self.workspace_id:
            raise StepError(
                "The automation may not change this page."
                if hidden
                else "The page is not in the workspace of the automation."
            )
        if not await rights.can(self.acting_id, page_id, action, workspace_id=self.workspace_id):
            raise StepError("The automation may not change this page.")

    async def require_workspace(self, action: str = "write") -> None:
        """A permanent failure when the acting account's role does not allow `action`."""
        if not await self.service.rights.allows(self.acting_id, self.workspace_id, action):
            raise StepError("The automation may not change this workspace.")

    async def write(self, doc_id: str, update_data: bytes, item: UUID | None = None) -> None:
        writer = self.service.writer
        if writer is None:
            raise StepError("Pages cannot be changed here.")
        await writer.write(doc_id, update_data, self.acting, item)

    async def mark(self, mark: str) -> None:
        """Marks the run, before it writes: what it writes may trigger others at once."""
        self.variables[mark] = True
        await self.service.mark_run(self.run_id, mark)

    async def notify(self, events: Sequence[Event]) -> int:
        return await self.service.emit(events)


def _door(context: Context, module: str) -> Any:
    """The core's entries get the `Context`; a module's, the narrower `StepContext`."""
    return context if module == CORE else StepContext(context, module)


def _info(row: Any) -> AutomationInfo:
    return AutomationInfo(
        id=row.id,
        workspace_id=row.workspace_id,
        name=row.name,
        description=row.description,
        trigger=row.trigger,
        steps=row.steps,
        offline_mode=row.offline_mode,
        author_id=row.author_id,
        state=row.state,
        suspended_reason=row.suspended_reason,
        consecutive_failures=row.consecutive_failures,
        created_at=row.created_at,
        updated_at=row.updated_at,
        has_hook=row.hook_hash is not None,
    )


def _run(row: Any) -> RunInfo:
    return RunInfo(
        id=row.id,
        automation_id=row.automation_id,
        workspace_id=row.workspace_id,
        trigger_type=row.trigger_type,
        triggered_by=row.triggered_by,
        acting_id=row.acting_id,
        device=row.device,
        depth=row.depth,
        parent_run_id=row.parent_run_id,
        state=row.state,
        reason=row.reason,
        log=row.log,
        error=row.error,
        spent_ms=row.spent_ms,
        due_at=row.due_at,
        created_at=row.created_at,
        finished_at=row.finished_at,
    )


# The only condition a device evaluates itself (`automation-engine.ts`).
DEVICE_CONDITION = "core.compare"
# The actions a device runs itself (`device-actions.ts`), with the outputs it gives
# (#374): any other output a device sends for them is not taken.
DEVICE_OUTPUTS: dict[str, tuple[str, ...]] = {
    "core.create_page": ("page_id", "title"),
    "core.set_properties": (),
    "core.change_tags": (),
    "core.move_page": (),
}
# How late a device's clock may be: a run that started earlier than that before the
# definition it ran is not continued (#375).
DEVICE_CLOCK_SKEW = timedelta(minutes=10)
# Names, in a run's variables, of the steps whose outputs a device sent (#359).
DEVICE_STEPS = "device_steps"
# A run started by a button click: its trigger data carries `via` = "button" (#744).
_is_button = func.coalesce(AutomationRun.variables["trigger"]["via"].astext, "") == "button"


class _NeedsServer(Exception):
    """The device cannot evaluate this condition: it stops before it."""


@dataclass(slots=True)
class _Replayed:
    cursor: list[dict[str, Any]]
    steps: dict[str, Any]
    error: dict[str, Any] | None


def _frames(cursor: Sequence[Any]) -> list[tuple[list[Any], int]] | None:
    """The positions of a cursor, without the attempts; None when it is malformed."""
    out: list[tuple[list[Any], int]] = []
    for frame in cursor:
        if not isinstance(frame, Mapping):
            return None
        path, i = frame.get("path"), frame.get("i")
        if not isinstance(path, list) or not isinstance(i, int) or isinstance(i, bool):
            return None
        out.append((list(path), i))
    return out


# Name of the cursor set once the buttons placed before 0.4.3 are recorded.
BUTTONS_LISTED = "buttons"


def _unattributed(automation_id: UUID) -> Any:
    """Once its automation is edited, a button nobody is known to have placed is to be
    chosen again."""
    return delete(AutomationButton).where(
        AutomationButton.automation_id == automation_id, AutomationButton.linked_by.is_(None)
    )


def _left(block_id: str, page_id: UUID) -> Any:
    """What a button ran before another choice is no longer at home in its page: its copies
    in other pages go on, and it asks if it is written back."""
    return (
        update(AutomationButton)
        .where(AutomationButton.block_id == block_id, AutomationButton.page_id == page_id)
        .values(page_id=None)
    )


def _without_device_values(variables: Mapping[str, Any]) -> dict[str, Any]:
    """The variables without the outputs a device sent (#359)."""
    device = set(variables.get(DEVICE_STEPS) or ())
    if not device:
        return dict(variables)
    steps = variables.get("steps") or {}
    return {
        # The message of an error it met too.
        **{key: value for key, value in variables.items() if key != "error"},
        "steps": {key: value for key, value in steps.items() if key not in device},
    }


def _steps_at(steps: list[Any], path: Sequence[Any]) -> list[Any]:
    """The list of steps a cursor frame walks: `[]` the top, `[2, "then"]` a branch."""
    current: Any = steps
    for index in range(0, len(path), 2):
        current = current[path[index]].get(path[index + 1], [])
    return list(current)


def without_secrets(
    registry: Registry, trigger: dict[str, Any], steps: list[Any]
) -> tuple[dict[str, Any], list[Any]]:
    """The definition as the API shows it: secrets replaced by {"secret": true}."""
    trigger, steps = copy.deepcopy(trigger), copy.deepcopy(steps)
    for config, name in secret_paths(registry, trigger, steps):
        if config.get(name) not in (None, ""):
            config[name] = dict(SECRET)
    return trigger, steps


class AutomationService:
    def __init__(
        self,
        engine: AsyncEngine,
        registry: Registry,
        rights: Rights,
        notifier: Notifier | None = None,
        writer: Writer | None = None,
        box: KeyBox | None = None,
        limits: Limits | None = None,
        clock: Callable[[], datetime] | None = None,
        wake: Callable[[], None] | None = None,
        pages: PageOrigins | None = None,
    ) -> None:
        self._engine = engine
        # Whether a module may be used in a workspace (an administrator may limit it to
        # some, #543); None: every module everywhere.
        self.module_allowed: Callable[[str, UUID], Awaitable[bool]] | None = None
        self.pages = pages
        self.registry = registry
        self.rights = rights
        self.notifier = notifier
        self.writer = writer
        self._box = box
        self.limits = limits or Limits()
        self._clock = clock or (lambda: datetime.now(UTC))
        self.wake = wake

    def now(self) -> datetime:
        return self._clock()

    # Definitions

    def _check(self, draft: Draft) -> None:
        name = draft.name.strip()
        if not name or len(name) > 200:
            raise DefinitionError("name", "a name of 1 to 200 characters")
        if draft.offline_mode not in ("online", "partial"):
            raise DefinitionError("offline_mode", "online or partial")
        if size([draft.trigger, draft.steps]) > MAX_DEFINITION:
            raise DefinitionError("steps", f"at most {MAX_DEFINITION} characters in all")
        self.registry.check_trigger(draft.trigger)
        self.registry.check_steps(draft.steps)

    def _seal(
        self, automation_id: UUID, draft: Draft, previous: AutomationInfo | None
    ) -> tuple[dict[str, Any], list[Any]]:
        """Encrypts the new secrets; {"secret": true} keeps the stored one."""
        trigger, steps = copy.deepcopy(draft.trigger), copy.deepcopy(draft.steps)
        kept: dict[tuple[str, str], Any] = {}
        _tag(trigger, steps)
        if previous is not None:
            old_trigger, old_steps = copy.deepcopy(previous.trigger), copy.deepcopy(previous.steps)
            _tag(old_trigger, old_steps)
            kept = {
                (str(config.get("__step", "")), name): config.get(name)
                for config, name in secret_paths(self.registry, old_trigger, old_steps)
            }
        for config, name in secret_paths(self.registry, trigger, steps):
            value = config.get(name)
            key = (str(config.get("__step", "")), name)
            if value == SECRET:
                if key not in kept or kept[key] in (None, ""):
                    raise DefinitionError(name, "the secret must be given again")
                config[name] = kept[key]
            elif isinstance(value, str) and value:
                if self._box is None:
                    raise Refused(
                        "secrets_unavailable",
                        "Secrets cannot be stored: the server has no TRAMEO_SECRETS_KEY.",
                    )
                sealed = self._box.seal(value, f"automation:{automation_id}")
                config[name] = {
                    "sealed": base64.b64encode(sealed.data).decode("ascii"),
                    "key": sealed.master_id,
                }
        _untag(trigger, steps)
        return trigger, steps

    def reveal(self, automation_id: UUID, value: Any) -> Any:
        """A stored secret, decrypted for the action that needs it."""
        if not (isinstance(value, dict) and "sealed" in value):
            return value
        if self._box is None:
            raise StepError("The secrets of the automation cannot be read: no TRAMEO_SECRETS_KEY.")
        try:
            return self._box.open(
                Sealed(str(value["key"]), base64.b64decode(value["sealed"])),
                f"automation:{automation_id}",
            )
        except Unreadable as exc:
            raise StepError("A secret of the automation cannot be read: give it again.") from exc

    async def list_for(self, workspace_id: UUID) -> list[AutomationInfo]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(Automation)
                .where(Automation.workspace_id == workspace_id)
                .order_by(Automation.name, Automation.id)
            )
            return [_info(row) for row in rows]

    async def get(self, automation_id: UUID) -> AutomationInfo:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(Automation).where(Automation.id == automation_id))
            ).first()
        if row is None:
            raise NotFound(automation_id)
        return _info(row)

    async def names(self, ids: Sequence[UUID]) -> dict[UUID, str]:
        if not ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(Automation.id, Automation.name).where(Automation.id.in_(list(ids)))
            )
            return {row.id: row.name for row in rows}

    async def create(self, workspace_id: UUID, author_id: UUID, draft: Draft) -> AutomationInfo:
        self._check(draft)
        async with self._engine.begin() as conn:
            # One at a time for a workspace, so that each counts the others.
            await conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(CAST(:id AS text), 249))"),
                {"id": str(workspace_id)},
            )
            count = await conn.scalar(
                select(func.count())
                .select_from(Automation)
                .where(Automation.workspace_id == workspace_id)
            )
            if (count or 0) >= MAX_AUTOMATIONS:
                raise Refused(
                    "too_many_automations",
                    f"A workspace holds {MAX_AUTOMATIONS} automations at most: delete some.",
                )
            automation_id = (await conn.execute(text("SELECT uuidv7()"))).scalar_one()
            trigger, steps = self._seal(automation_id, draft, None)
            row = (
                await conn.execute(
                    insert(Automation)
                    .values(
                        id=automation_id,
                        workspace_id=workspace_id,
                        name=draft.name.strip(),
                        description=draft.description,
                        trigger=trigger,
                        steps=steps,
                        offline_mode=draft.offline_mode,
                        author_id=author_id,
                    )
                    .returning(*Automation.__table__.c)
                )
            ).one()
        return _info(row)

    async def update(
        self,
        automation_id: UUID,
        draft: Draft,
        editor_id: UUID,
        base_revision: str | None = None,
    ) -> AutomationInfo:
        """The manager who edits it becomes its author (#543): runs without a person behind
        them then act with the rights of who decided what they do, as after `reassign`.

        `base_revision`: the revision the change was made from; refused when the automation
        is no longer at it, so that nobody's change is overwritten unseen (#920)."""
        self._check(draft)
        async with self._engine.begin() as conn:
            # Locked: of two changes sent together, the second one sees the first.
            current = (
                await conn.execute(
                    select(Automation).where(Automation.id == automation_id).with_for_update()
                )
            ).first()
            if current is None:
                raise NotFound(automation_id)
            previous = _info(current)
            if base_revision is not None and base_revision != previous.revision:
                raise Refused(
                    "automation_changed",
                    "Someone else changed this automation since you opened it.",
                )
            trigger, steps = self._seal(automation_id, draft, previous)
            row = (
                await conn.execute(
                    update(Automation)
                    .where(Automation.id == automation_id)
                    .values(
                        name=draft.name.strip(),
                        description=draft.description,
                        trigger=trigger,
                        steps=steps,
                        offline_mode=draft.offline_mode,
                        author_id=editor_id,
                        updated_at=self.now(),
                    )
                    .returning(*Automation.__table__.c)
                )
            ).first()
            await conn.execute(_unattributed(automation_id))
        if row is None:
            raise NotFound(automation_id)
        return _info(row)

    async def new_hook(self, automation_id: UUID) -> str:
        """A new secret for the automation's incoming webhook URL (#215), replacing the
        previous one. Only its hash is kept: the secret is shown once."""
        secret = HOOK_PREFIX + secrets.token_urlsafe(32)
        await self._set_state(automation_id, hook_hash=hook_hash(secret))
        return secret

    async def active_with(self, trigger_types: Sequence[str]) -> list[AutomationInfo]:
        """The active automations whose trigger is one of these types (time triggers)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(Automation).where(
                    Automation.state == "active",
                    Automation.trigger["type"].astext.in_(list(trigger_types)),
                )
            )
            return [_info(row) for row in rows]

    async def by_hook(self, secret: str) -> AutomationInfo | None:
        """The automation whose incoming webhook URL has this secret."""
        if not secret.startswith(HOOK_PREFIX) or len(secret) > 100:
            return None
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(Automation).where(Automation.hook_hash == hook_hash(secret))
                )
            ).first()
        return _info(row) if row is not None else None

    async def delete(self, automation_id: UUID) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(delete(Automation).where(Automation.id == automation_id))

    async def _set_state(self, automation_id: UUID, **values: Any) -> AutomationInfo:
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    update(Automation)
                    .where(Automation.id == automation_id)
                    .values(**values, updated_at=self.now())
                    .returning(*Automation.__table__.c)
                )
            ).first()
        if row is None:
            raise NotFound(automation_id)
        return _info(row)

    async def pause(self, automation_id: UUID) -> AutomationInfo:
        return await self._set_state(automation_id, state="paused", suspended_reason=None)

    async def resume(self, automation_id: UUID) -> AutomationInfo:
        """Active again, from a pause or a suspension, with its failures forgotten. An
        automation whose author left must be reassigned instead."""
        current = await self.get(automation_id)
        if not await self._author_manages(current):
            raise Refused(
                "automation_author_left",
                "The author of this automation can no longer manage it: reassign it.",
            )
        return await self._set_state(
            automation_id, state="active", suspended_reason=None, consecutive_failures=0
        )

    async def reassign(self, automation_id: UUID, author_id: UUID) -> AutomationInfo:
        """The new author is the manager who reassigns; the automation is active again."""
        async with self._engine.begin() as conn:
            await conn.execute(_unattributed(automation_id))
        return await self._set_state(
            automation_id,
            author_id=author_id,
            state="active",
            suspended_reason=None,
            consecutive_failures=0,
        )

    async def _author_manages(self, automation: AutomationInfo) -> bool:
        return await self.scope(automation.author_id, automation.workspace_id) is not None

    # Members allowed to manage their own automations (#211)

    async def scope(self, user_id: UUID, workspace_id: UUID) -> Scope | None:
        """All the automations of the workspace (its owners), only the account's own (a
        member granted the permission, while their role lets them write), or none."""
        if await self.rights.manages(user_id, workspace_id):
            return "all"
        if user_id in await self.managers(workspace_id) and await self.rights.allows(
            user_id, workspace_id, "write"
        ):
            return "own"
        return None

    async def managers(self, workspace_id: UUID) -> set[UUID]:
        """The members granted "Manage automations" (owners need no grant)."""
        async with self._engine.connect() as conn:
            return set(
                (
                    await conn.execute(
                        select(AutomationManager.user_id).where(
                            AutomationManager.workspace_id == workspace_id
                        )
                    )
                ).scalars()
            )

    async def set_manager(
        self, workspace_id: UUID, user_id: UUID, granted: bool, by: UUID | None = None
    ) -> None:
        """Grants or revokes "Manage automations"; once revoked, the member's automations
        are suspended until someone who manages them becomes their author."""
        async with self._engine.begin() as conn:
            if granted:
                await conn.execute(
                    insert(AutomationManager)
                    .values(workspace_id=workspace_id, user_id=user_id, granted_by=by)
                    .on_conflict_do_nothing()
                )
            else:
                await conn.execute(
                    delete(AutomationManager).where(
                        AutomationManager.workspace_id == workspace_id,
                        AutomationManager.user_id == user_id,
                    )
                )
        if not granted:
            await self.suspend_authors_who_left(workspace_id, user_id)

    # Buttons

    async def link_button(
        self, automation_id: UUID, block_id: str, by: UUID, page_id: UUID
    ) -> None:
        """Records who chose the automation a button runs, and where (checked by the
        caller)."""
        async with self._engine.begin() as conn:
            await conn.execute(_left(block_id, page_id))
            await conn.execute(
                insert(AutomationButton)
                .values(
                    automation_id=automation_id, block_id=block_id, linked_by=by, page_id=page_id
                )
                .on_conflict_do_update(
                    index_elements=["automation_id", "block_id"],
                    set_={"linked_by": by, "page_id": page_id},
                )
            )

    async def unlink_button(self, block_id: str, page_id: UUID) -> None:
        """The button of this page runs nothing any more."""
        async with self._engine.begin() as conn:
            await conn.execute(_left(block_id, page_id))

    async def button_link(
        self, automation: AutomationInfo, block_id: str
    ) -> tuple[bool, UUID | None]:
        """Whether a button may run the automation: chosen by its author, or by someone who
        manages all the automations, and who still does. Then the page it was chosen in."""
        async with self._engine.connect() as conn:
            found = (
                await conn.execute(
                    select(AutomationButton.linked_by, AutomationButton.page_id).where(
                        AutomationButton.automation_id == automation.id,
                        AutomationButton.block_id == block_id,
                    )
                )
            ).first()
        if found is None:
            return False, None
        if found.linked_by is None:
            return True, found.page_id
        scope = await self.scope(found.linked_by, automation.workspace_id)
        linked = scope == "all" or (scope == "own" and found.linked_by == automation.author_id)
        return linked, found.page_id

    async def buttons_listed(self) -> bool:
        async with self._engine.connect() as conn:
            found = await conn.scalar(
                select(AutomationCursor.name).where(AutomationCursor.name == BUTTONS_LISTED)
            )
        return found is not None

    async def list_buttons(self, buttons: Mapping[tuple[UUID, str], UUID | None]) -> None:
        """Records the buttons placed before 0.4.3, once, with their page."""
        async with self._engine.begin() as conn:
            first = await conn.execute(
                insert(AutomationCursor)
                .values(name=BUTTONS_LISTED, position=0)
                .on_conflict_do_nothing()
            )
            if not first.rowcount:
                return
            for (automation_id, block_id), page_id in buttons.items():
                await conn.execute(
                    insert(AutomationButton)
                    .values(automation_id=automation_id, block_id=block_id, page_id=page_id)
                    .on_conflict_do_nothing()
                )

    async def ids(self) -> list[UUID]:
        """Every automation of the instance."""
        async with self._engine.connect() as conn:
            return list((await conn.execute(select(Automation.id))).scalars())

    # Holds (instance administrators)

    async def holds(self) -> list[str]:
        async with self._engine.connect() as conn:
            return list((await conn.execute(select(AutomationHold.scope))).scalars())

    async def set_hold(self, scope: UUID | None, held: bool, by: UUID) -> list[str]:
        key = INSTANCE if scope is None else str(scope)
        async with self._engine.begin() as conn:
            if held:
                await conn.execute(
                    insert(AutomationHold).values(scope=key, held_by=by).on_conflict_do_nothing()
                )
            else:
                await conn.execute(delete(AutomationHold).where(AutomationHold.scope == key))
        return await self.holds()

    async def _held(self, conn: AsyncConnection, workspace_id: UUID) -> bool:
        found = await conn.execute(
            select(AutomationHold.scope).where(
                AutomationHold.scope.in_([INSTANCE, str(workspace_id)])
            )
        )
        return found.first() is not None

    # Runs

    def personal(self, automation: AutomationInfo) -> bool:
        """Whether a person is behind its runs (manual, button, page change), who then acts
        with their own rights; otherwise (schedule, date, webhook, unknown trigger) a run
        acts with its author's rights."""
        trigger = self.registry.triggers.get(automation.trigger.get("type", ""))
        return trigger.personal if trigger is not None else False

    async def start(
        self,
        automation_id: UUID,
        trigger_data: Mapping[str, Any] | None = None,
        triggered_by: UUID | None = None,
        *,
        source: Acting | None = None,
        device: str | None = None,
        key: str | None = None,
        personal_only: bool = False,
        in_person: bool = False,
        wait: bool = False,
    ) -> RunInfo | None:
        """Starts a run, or records why it cannot start (`refused`, `stopped`).

        `source`: the run whose change triggered this one (page triggers, #247). `key`:
        what started it (a change); a key already used for this automation starts nothing
        and returns None. `personal_only`: refuses an automation that would act with its
        author's rights, checked on the automation the run starts from (#467, #525).
        `in_person`: `triggered_by` is behind the run whatever its trigger ("Run now",
        #543), and it acts with their rights. `wait`: over its rate, nothing is recorded and
        `OverRate` is raised, for the caller to try again later (dates reached, #906).
        """
        automation = await self.get(automation_id)
        if personal_only and not self.personal(automation):
            raise Refused("not_a_button", "This automation is not run by a button.")
        depth = source.depth + 1 if source is not None else 0
        if source is not None and source.automation_id == automation_id:
            # An automation never triggers itself: nothing is recorded.
            raise Refused("automation_self", "An automation does not trigger itself.")
        acting = (
            triggered_by
            if (in_person or self.personal(automation)) and triggered_by is not None
            else automation.author_id
        )
        # A button click is rate-limited against that person's own clicks, not the shared
        # rate, so one member's clicks do not stop the automation for everyone (#744).
        clicker = triggered_by if (trigger_data or {}).get("via") == "button" else None
        now = self.now()
        reason: str | None = None
        state = "queued"
        if automation.state != "active":
            state, reason = "refused", automation.state
        elif not await self._author_manages(automation):
            state, reason = "refused", "author_left"
        elif not await self._trigger_allowed(automation):
            state, reason = "refused", "module"
        elif depth > self.limits.max_depth:
            state, reason = "stopped", "depth"

        # What a run wrote, and what it starts, keep its marks.
        marks = await self._marks(source.run_id) if source is not None else {}

        def run_row(state: str, reason: str | None) -> Any:
            return (
                insert(AutomationRun)
                .values(
                    automation_id=automation_id,
                    workspace_id=automation.workspace_id,
                    trigger_type=automation.trigger.get("type", ""),
                    triggered_by=triggered_by,
                    acting_id=acting,
                    device=device,
                    depth=depth,
                    parent_run_id=source.run_id if source is not None else None,
                    state=state,
                    reason=reason,
                    # Never run, it keeps no definition (as for a device's run, #743).
                    definition=automation.steps if state == "queued" else [],
                    cursor=[{"path": [], "i": 0, "attempts": 0}],
                    variables={"trigger": kept(trigger_data or {}), "steps": {}, **marks},
                    due_at=now if state == "queued" else None,
                    finished_at=None if state == "queued" else now,
                    created_at=now,
                    source_key=key,
                )
                .on_conflict_do_nothing(
                    index_elements=["automation_id", "source_key"],
                    index_where=text("source_key IS NOT NULL"),
                )
                .returning(*AutomationRun.__table__.c)
            )

        row, state, reason = await self._guarded_insert(
            automation, state, reason, now, run_row, clicker=clicker, wait=wait
        )
        if row is None:
            return None
        run = _run(row)
        if reason == "author_left":
            await self._suspend(automation, "author_left")
        elif reason == "depth":
            await self._report(automation, FAILED, run, "high", managers=True)
        elif reason in ("per_minute", "per_day") and clicker is None:
            # A member's own clicks never suspend the automation for everyone (#744).
            await self._maybe_suspend_for_rate(automation, now)
        if state == "queued" and self.wake is not None:
            self.wake()
        return run

    async def record_device_run(
        self,
        automation_id: UUID,
        run_id: UUID,
        trigger_data: Mapping[str, Any],
        triggered_by: UUID,
        *,
        device: str,
        started_at: datetime,
        definition_at: datetime,
        finished: bool,
        failed: bool,
        log: list[Any],
        cursor: list[dict[str, Any]],
        variables: dict[str, Any],
        error: str | None = None,
    ) -> tuple[RunInfo, bool]:
        """A run started on a device without a network (#246), sent at the reconnection:
        done there (`finished`), or to be continued here from its cursor and variables.

        The device chose the run's id: sent again, it is not recorded twice (the second
        value is False then). A run made from a definition changed since is recorded but
        not continued; nor is one the guards refuse now (paused, held, over its rate).
        """
        automation = await self.get(automation_id)
        now = self.now()
        # When the device says it started, within what can be true (#375): not after now,
        # nor before the definition it ran, give or take a device clock running late. A run
        # the device finished is not continued, so its `definition_at` is never checked and
        # could claim a time before the automation existed; its floor is the automation's
        # own creation, which the server knows (#745).
        floor = automation.created_at if finished else definition_at
        started = min(max(started_at, floor), now)
        state, reason = ("failed" if failed else "succeeded"), None
        device_steps: dict[str, Any] = {}
        device_error: dict[str, Any] | None = None
        if not finished:
            state = "queued"
            if automation.updated_at != definition_at:
                state, reason = "stopped", "changed"
            elif automation.state != "active":
                state, reason = "refused", automation.state
            elif not await self._author_manages(automation):
                state, reason = "refused", "author_left"
            elif started_at < definition_at - DEVICE_CLOCK_SKEW:
                state, reason = "refused", "device_time"
            else:
                # The device's word is not taken (#359): the server walks the definition
                # again and must stop where the device says it stopped.
                replayed = await self._replay_device_run(
                    automation,
                    run_id,
                    trigger_data,
                    variables,
                    triggered_by,
                    started,
                )
                if replayed is None or _frames(replayed.cursor) != _frames(cursor):
                    state, reason = "refused", "device_cursor"
                else:
                    cursor = replayed.cursor
                    device_steps = replayed.steps
                    device_error = replayed.error

        def run_row(state: str, reason: str | None) -> Any:
            # A run not taken (stopped, refused) is never continued and shows no log, so it
            # keeps neither the definition it would have run nor the device's log (#743,
            # #751): only enough to say a run came and was turned away.
            taken = state in ("queued", "failed", "succeeded")
            return (
                insert(AutomationRun)
                .values(
                    id=run_id,
                    automation_id=automation_id,
                    workspace_id=automation.workspace_id,
                    trigger_type=automation.trigger.get("type", ""),
                    triggered_by=triggered_by,
                    acting_id=triggered_by,
                    device=device[:200],
                    depth=0,
                    parent_run_id=None,
                    state=state,
                    reason=reason,
                    definition=automation.steps if taken else [],
                    cursor=cursor if state == "queued" else [],
                    variables={
                        "trigger": kept(trigger_data),
                        # Only the outputs of the steps the device ran (#359).
                        "steps": device_steps,
                        DEVICE_STEPS: sorted(device_steps),
                        # Stopped inside an error handler: its error.
                        **({"error": device_error} if device_error is not None else {}),
                    },
                    log=log if taken else [],
                    error=error if state in ("failed", "succeeded") else None,
                    due_at=now if state == "queued" else None,
                    finished_at=None if state == "queued" else now,
                    created_at=started,
                )
                .on_conflict_do_nothing(index_elements=["id"])
                .returning(*AutomationRun.__table__.c)
            )

        # A device run is a button click, rate-limited against that person's clicks (#744).
        row, state, reason = await self._guarded_insert(
            automation, state, reason, now, run_row, device=True, clicker=triggered_by
        )
        if row is None:
            return await self.get_run(run_id), False
        run = _run(row)
        # A run the device says it finished is its word only: it neither suspends the
        # automation nor clears its failures (#730).
        if state == "queued" and self.wake is not None:
            self.wake()
        return run, True

    async def _guarded_insert(
        self,
        automation: AutomationInfo,
        state: str,
        reason: str | None,
        now: datetime,
        statement: Callable[[str, str | None], Any],
        *,
        device: bool = False,
        clicker: UUID | None = None,
        wait: bool = False,
    ) -> tuple[Any, str, str | None]:
        """Inserts a run (`statement` for its state and reason), refused when its workspace
        is held or the automation over its rate; the row (None when it existed already),
        the state and the reason. A run a `device` finished counts toward the rate too
        (#730). `clicker`: a button click, rate-limited against that person's clicks (#744).
        `wait`: raises `OverRate` instead of recording a run over the rate."""
        async with self._engine.begin() as conn:
            # One automation's runs count and insert one at a time, so runs started at the
            # same moment cannot each pass the rate before the others are recorded (#749).
            # The lock is per automation and released when the transaction ends.
            await conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:id))"), {"id": str(automation.id)}
            )
            if state == "queued" and await self._held(conn, automation.workspace_id):
                state, reason = "refused", "held"
            if state == "queued" or (device and state in ("failed", "succeeded")):
                reason = await self._over_rate(conn, automation.id, now, clicker)
                if reason is not None:
                    if wait:
                        raise OverRate(reason)
                    state = "refused"
            row = (await conn.execute(statement(state, reason))).first()
        return row, state, reason

    async def dispatch(
        self,
        workspace_id: UUID,
        trigger_type: str,
        data: Mapping[str, Any],
        by: UUID | None,
        *,
        source: Acting | None = None,
        key: str,
    ) -> int:
        """An event for the active automations of a workspace whose trigger is of this
        type and matches it; returns how many runs it started."""
        trigger = self.registry.triggers.get(trigger_type)
        if trigger is None:
            return 0
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(Automation).where(
                    Automation.workspace_id == workspace_id,
                    Automation.state == "active",
                    Automation.trigger["type"].astext == trigger_type,
                )
            )
            automations = [_info(row) for row in rows]
        started = 0
        for automation in automations:
            config = dict(automation.trigger.get("config") or {})
            try:
                if trigger.matches is not None and not trigger.matches(config, data):
                    continue
            except Exception:
                logger.exception("automation %s: trigger filter failed", automation.id)
                continue
            try:
                run = await self.start(automation.id, data, by, source=source, key=key)
            except Refused:
                continue
            if run is not None:
                started += 1
        return started

    async def cursor(self, name: str, start: Callable[[], Awaitable[int]]) -> int:
        """Where a dispatcher stands; set to `start()` the first time (nothing older is
        dispatched)."""
        async with self._engine.connect() as conn:
            found = (
                await conn.execute(
                    select(AutomationCursor.position).where(AutomationCursor.name == name)
                )
            ).scalar_one_or_none()
        if found is not None:
            return int(found)
        position = await start()
        await self.set_cursor(name, position)
        return position

    async def set_cursor(self, name: str, position: int) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(AutomationCursor)
                .values(name=name, position=position)
                .on_conflict_do_update(index_elements=["name"], set_={"position": position})
            )

    async def keys_used(self, automation_id: UUID, keys: Sequence[str]) -> set[str]:
        """Those of these keys that started a run of this automation already."""
        async with self._engine.connect() as conn:
            found = await conn.execute(
                select(AutomationRun.source_key).where(
                    AutomationRun.automation_id == automation_id,
                    AutomationRun.source_key == func.any(cast(list(keys), ARRAY(Text))),
                )
            )
            return {str(key) for key in found.scalars()}

    async def waiting_dates(self) -> dict[UUID, datetime]:
        """The automations with dates reached that wait for the rate, and the earliest of
        these dates (#906). Kept in the database: a restart loses none."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AutomationCursor).where(AutomationCursor.name.startswith(WAITING_PREFIX))
            )
            return {
                UUID(row.name.removeprefix(WAITING_PREFIX)): datetime.fromtimestamp(
                    row.position, UTC
                )
                for row in rows
            }

    async def set_waiting_date(self, automation_id: UUID, since: datetime | None) -> None:
        name = f"{WAITING_PREFIX}{automation_id}"
        if since is not None:
            await self.set_cursor(name, math.floor(since.timestamp()))
            return
        async with self._engine.begin() as conn:
            await conn.execute(delete(AutomationCursor).where(AutomationCursor.name == name))

    async def _over_rate(
        self, conn: AsyncConnection, automation_id: UUID, now: datetime, clicker: UUID | None = None
    ) -> str | None:
        """Whether the automation is over its per-minute or per-day rate. `clicker`: the run
        is a button click by that person, so it counts only against that person's own clicks,
        and the shared rate below counts every run but those clicks (#744). One member's
        clicks then neither refuse another member's nor fill the automation's shared rate."""
        # A refused run (held, over its rate, module off, author gone) did nothing and does
        # not count. A device run stopped because the definition changed since still ran its
        # steps on the device, so it counts toward the rate like any other run (#748).
        counted = AutomationRun.state != "refused"
        if clicker is not None:
            counted = and_(counted, _is_button, AutomationRun.triggered_by == clicker)
        else:
            counted = and_(counted, ~_is_button)
        # A run reported by a device carries the time it started there, maybe long ago: it
        # counts from when it reached the server (queued or finished then, #731).
        seen = case(
            (AutomationRun.device.is_(None), AutomationRun.created_at),
            else_=func.greatest(
                AutomationRun.created_at,
                func.coalesce(
                    AutomationRun.finished_at, AutomationRun.due_at, AutomationRun.created_at
                ),
            ),
        )
        minute, day = (
            await conn.execute(
                select(
                    func.count().filter(seen > now - timedelta(minutes=1)),
                    func.count(),
                ).where(
                    AutomationRun.automation_id == automation_id,
                    seen > now - timedelta(days=1),
                    counted,
                )
            )
        ).one()
        if minute >= self.limits.per_minute:
            return "per_minute"
        if day >= self.limits.per_day:
            return "per_day"
        return None

    async def _maybe_suspend_for_rate(self, automation: AutomationInfo, now: datetime) -> None:
        async with self._engine.connect() as conn:
            refused = (
                await conn.execute(
                    select(func.count()).where(
                        AutomationRun.automation_id == automation.id,
                        AutomationRun.state == "refused",
                        AutomationRun.reason.in_(["per_minute", "per_day"]),
                        # Clicks refused against one member's own rate never suspend (#744).
                        ~_is_button,
                        AutomationRun.created_at > now - timedelta(hours=1),
                    )
                )
            ).scalar_one()
        if refused >= self.limits.refused_to_suspend:
            await self._suspend(automation, "rate")

    async def suspend_for_module(self, module_id: str, kept: Sequence[str] | None = None) -> int:
        """Suspends the active automations that use a trigger, condition or action of a
        module being removed or disabled (#108), or limited to other workspaces than
        `kept` (#543); their managers are told. Returns how many."""
        prefix = f"x.{module_id}."
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(select(Automation).where(Automation.state == "active"))
            ).all()
        found = 0
        for row in rows:
            if kept and str(row.workspace_id) in kept:
                continue
            if uses_prefix(row.trigger, prefix) or uses_prefix(row.steps, prefix):
                await self._suspend(_info(row), "module")
                found += 1
        return found

    async def _suspend(self, automation: AutomationInfo, reason: str) -> None:
        async with self._engine.begin() as conn:
            changed = (
                await conn.execute(
                    update(Automation)
                    .where(Automation.id == automation.id, Automation.state == "active")
                    .values(state="suspended", suspended_reason=reason, updated_at=self.now())
                    .returning(Automation.id)
                )
            ).first()
        if changed is None:
            return
        managers = await self.rights.managers(automation.workspace_id)
        recipients = list(dict.fromkeys([automation.author_id, *managers]))
        await self.emit(
            [
                Event(
                    SUSPENDED,
                    recipients,
                    payload={
                        "automation_id": str(automation.id),
                        "workspace_id": str(automation.workspace_id),
                        "name": automation.name,
                        "reason": reason,
                    },
                    dedup_key=f"{automation.id}:{self.now().isoformat()}",
                )
            ]
        )

    async def _report(
        self,
        automation: AutomationInfo,
        event_type: str,
        run: RunInfo,
        severity: str,
        *,
        managers: bool = False,
    ) -> None:
        recipients = [automation.author_id]
        if managers:
            recipients += await self.rights.managers(automation.workspace_id)
        await self.emit(
            [
                Event(
                    event_type,
                    list(dict.fromkeys(recipients)),
                    severity=severity,  # type: ignore[arg-type]
                    payload={
                        "automation_id": str(automation.id),
                        "workspace_id": str(automation.workspace_id),
                        "run_id": str(run.id),
                        "name": automation.name,
                        "error": run.error or run.reason or "",
                    },
                    dedup_key=str(run.id),
                )
            ]
        )

    async def emit(self, events: Sequence[Event]) -> int:
        if self.notifier is None or not events:
            return 0
        async with self._engine.begin() as conn:
            made = await self.notifier.emit(conn, events)
        self.notifier.kick()
        return made

    async def runs(self, automation_id: UUID, limit: int = 50) -> list[RunInfo]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AutomationRun)
                .where(AutomationRun.automation_id == automation_id)
                .order_by(AutomationRun.created_at.desc(), AutomationRun.id.desc())
                .limit(limit)
            )
            return [_run(row) for row in rows]

    async def last_runs(self, workspace_id: UUID) -> dict[UUID, RunInfo]:
        """The latest run of each automation of a workspace."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AutomationRun)
                .where(AutomationRun.workspace_id == workspace_id)
                .ext(distinct_on(AutomationRun.automation_id))
                .order_by(
                    AutomationRun.automation_id,
                    AutomationRun.created_at.desc(),
                    AutomationRun.id.desc(),
                )
            )
            return {row.automation_id: _run(row) for row in rows}

    async def get_run(self, run_id: UUID) -> RunInfo:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(AutomationRun).where(AutomationRun.id == run_id))
            ).first()
        if row is None:
            raise NotFound(run_id)
        return _run(row)

    # The runner

    async def take_due(self, busy: Collection[UUID] = ()) -> tuple[UUID, set[UUID]] | None:
        """The next run to advance, leased so that no other runner takes it meanwhile, with
        its workspace and the person it acts for; those of `busy` wait."""
        now = self.now()
        async with self._engine.begin() as conn:
            query = select(
                AutomationRun.id, AutomationRun.workspace_id, AutomationRun.acting_id
            ).where(
                AutomationRun.state.in_(["queued", "running", "waiting"]),
                AutomationRun.due_at <= now,
            )
            if busy:
                query = query.where(
                    AutomationRun.workspace_id.not_in(busy),
                    func.coalesce(AutomationRun.acting_id.not_in(busy), True),
                )
            row = (
                await conn.execute(
                    query.order_by(AutomationRun.due_at).limit(1).with_for_update(skip_locked=True)
                )
            ).first()
            if row is None:
                return None
            # A run left halfway cannot start again forever: each time uses up a share of
            # its time.
            share = math.ceil(self.limits.max_seconds * 1000 / MAX_RESUMED)
            await conn.execute(
                update(AutomationRun)
                .where(AutomationRun.id == row.id)
                .values(
                    state="running",
                    due_at=now + LEASE,
                    spent_ms=case(
                        (AutomationRun.state == "running", AutomationRun.spent_ms + share),
                        else_=AutomationRun.spent_ms,
                    ),
                )
            )
        return row.id, {i for i in (row.workspace_id, row.acting_id) if i is not None}

    async def advance(self, run_id: UUID) -> RunInfo:
        """Runs steps until the end, a wait for a retry, a failure or the time limit."""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(AutomationRun).where(AutomationRun.id == run_id))
            ).first()
        if row is None or row.state in FINISHED:
            raise NotFound(run_id)
        automation = await self.get(row.automation_id)
        progress = _Progress(
            run_id=row.id,
            cursor=copy.deepcopy(row.cursor),
            variables=copy.deepcopy(row.variables),
            log=copy.deepcopy(row.log),
            spent=row.spent_ms,
        )
        steps: list[Any] = row.definition
        context = Context(
            service=self,
            run_id=row.id,
            automation_id=automation.id,
            automation_name=automation.name,
            author_id=automation.author_id,
            workspace_id=row.workspace_id,
            acting_id=row.acting_id,
            triggered_by=row.triggered_by,
            depth=row.depth,
            now=self.now(),
            variables=progress.variables,
        )
        budget = self.limits.max_seconds * 1000
        if automation.state != "active":
            # Paused or suspended meanwhile: the run ends here.
            return await self._save(
                progress, "stopped", reason=automation.state, finished_at=self.now(), due_at=None
            )
        while progress.cursor:
            frame = progress.cursor[-1]
            items = _steps_at(steps, frame["path"])
            if frame["i"] >= len(items):
                progress.cursor.pop()
                continue
            if progress.spent >= budget:
                return await self._end(automation, progress, "stopped", _TOO_LONG, reason="time")
            index = frame["i"]
            step = items[index]
            started = clock_time.monotonic()
            context.now = self.now()
            entry: dict[str, Any] = {
                "step": step["id"],
                "type": step["type"],
                "at": context.now.isoformat(),
            }
            # Conditions of modules get the time left, like actions (#567).
            remaining = max(0.001, (budget - progress.spent) / 1000)
            if step["type"] == "if":
                try:
                    result = await asyncio.wait_for(
                        self._condition(context, step["condition"], automation.id),
                        timeout=remaining,
                    )
                except TimeoutError:
                    progress.record(entry, started, result="error", error=_TOO_LONG)
                    return await self._end(
                        automation, progress, "stopped", _TOO_LONG, reason="time"
                    )
                except StepError as exc:
                    progress.record(entry, started, result="error", error=exc.message)
                    return await self._end(automation, progress, "failed", exc.message)
                progress.record(entry, started, result=bool(result))
                frame["i"] = index + 1
                branch = "then" if result else "else"
                progress.cursor.append(
                    {"path": [*frame["path"], index, branch], "i": 0, "attempts": 0}
                )
                continue
            action = self.registry.actions.get(step["action"])
            entry["action"] = step["action"]
            entry["attempt"] = frame["attempts"] + 1
            try:
                outputs = await self._run_action(context, automation, step, action, remaining)
            except TimeoutError:
                progress.record(entry, started, result="error", error=_TOO_LONG)
                return await self._end(automation, progress, "stopped", _TOO_LONG, reason="time")
            except StepError as exc:
                entry.update(exc.details)
                progress.record(entry, started, result="error", error=exc.message)
                ended = await self._fail_step(
                    automation, progress, frame, step, exc.message, retry=exc.temporary
                )
                if ended is not None:
                    return ended
                continue
            except Exception:
                logger.exception("automation %s: step %s failed", automation.id, step["id"])
                progress.record(entry, started, result="error", error=_UNEXPECTED)
                ended = await self._fail_step(
                    automation, progress, frame, step, _UNEXPECTED, retry=False
                )
                if ended is not None:
                    return ended
                continue
            room = MAX_VARIABLES - size(progress.variables)
            marks = {k: True for k in MARKS if (outputs or {}).get(k) is True}
            part, cut = kept_part(outputs or {}, min(MAX_KEPT, room))
            outputs = {**part, **marks}
            if cut:
                # The steps after it do not get all of it: the history says so (#884).
                entry["cut"] = True
            logged = action.logged if action is not None else ()
            progress.record(
                entry,
                started,
                result="ok",
                **{k: outputs[k] for k in logged if k in outputs},
            )
            progress.variables["steps"][step["id"]] = outputs
            frame["i"] = index + 1
            frame["attempts"] = 0
            # Saved after each step: a restart resumes after the last one done.
            await self._save(progress, "running")
        run = await self._save(progress, "succeeded", finished_at=self.now(), due_at=None)
        await self._succeeded(automation)
        return run

    async def _run_action(
        self,
        context: Context,
        automation: AutomationInfo,
        step: dict[str, Any],
        action: Action | None,
        time_left: float,
    ) -> Mapping[str, Any] | None:
        """Runs an action step within `time_left` seconds: its outputs. Raises `StepError`,
        or `TimeoutError`."""
        if action is None or action.run is None:
            raise StepError(f"The action “{step['action']}” is not available.")
        await self._require_module(action.module, automation.workspace_id)
        variables = context.variables
        # Settings without {{variables}} (a JSON body, resolved by its action once parsed)
        # are given as written.
        verbatim = {x.name for x in action.settings if not x.variables}
        # Values made on a device never reach these settings (#359).
        guarded = {x.name for x in action.settings if not x.device_values}
        trusted = _without_device_values(variables)
        given = {
            key: self.reveal(automation.id, value)
            for key, value in (step.get("config") or {}).items()
        }
        safe = {k: v for k, v in given.items() if k in guarded and k not in verbatim}
        free = {k: v for k, v in given.items() if k not in guarded and k not in verbatim}
        try:
            filled = {
                **resolve(safe, trusted, context.now),
                **resolve(free, variables, context.now),
            }
        except TooLong as exc:
            raise StepError(_TOO_MUCH) from exc
        config = {key: filled.get(key, value) for key, value in given.items()}
        return await asyncio.wait_for(
            action.run(_door(context, action.module), config), timeout=time_left
        )

    async def _fail_step(
        self,
        automation: AutomationInfo,
        progress: _Progress,
        frame: dict[str, Any],
        step: dict[str, Any],
        message: str,
        *,
        retry: bool,
    ) -> RunInfo | None:
        """After a failed step: a wait for a retry, its error handler (None: the run goes
        on), or the end of the run."""
        retries = self.limits.retries
        if retry and frame["attempts"] < len(retries):
            delay = retries[frame["attempts"]]
            frame["attempts"] += 1
            return await self._save(
                progress, "waiting", due_at=self.now() + timedelta(seconds=delay)
            )
        index = frame["i"]
        frame["i"] = index + 1
        frame["attempts"] = 0
        if step.get("catch"):
            progress.variables["error"] = {"message": message, "step": step["id"]}
            handler = [*frame["path"], index, "catch"]
            progress.cursor.append({"path": handler, "i": 0, "attempts": 0})
            return None
        return await self._end(automation, progress, "failed", message)

    async def _end(
        self,
        automation: AutomationInfo,
        progress: _Progress,
        state: str,
        error: str,
        reason: str | None = None,
    ) -> RunInfo:
        """Ends a run that failed or was stopped, and counts the failure."""
        run = await self._save(
            progress,
            state,
            error=error,
            finished_at=self.now(),
            due_at=None,
            **({"reason": reason} if reason is not None else {}),
        )
        await self._failed(automation, run)
        return run

    async def mark_run(self, run_id: UUID, mark: str) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                update(AutomationRun)
                .where(AutomationRun.id == run_id)
                .values(variables=AutomationRun.variables.op("||")(cast({mark: True}, JSONB)))
            )

    async def _marks(self, run_id: UUID) -> dict[str, bool]:
        async with self._engine.connect() as conn:
            found = await conn.execute(
                select(AutomationRun.variables).where(AutomationRun.id == run_id)
            )
            variables = found.scalar_one_or_none() or {}
        return {mark: True for mark in MARKS if carries(variables, mark)}

    async def _save(self, progress: _Progress, state: str, **values: Any) -> RunInfo:
        async with self._engine.begin() as conn:
            saved = (
                await conn.execute(
                    update(AutomationRun)
                    .where(AutomationRun.id == progress.run_id)
                    .values(
                        state=state,
                        cursor=progress.cursor,
                        variables=progress.variables,
                        log=progress.log,
                        spent_ms=progress.spent,
                        **values,
                    )
                    .returning(*AutomationRun.__table__.c)
                )
            ).one()
        return _run(saved)

    async def _replay_device_run(
        self,
        automation: AutomationInfo,
        run_id: UUID,
        trigger_data: Mapping[str, Any],
        variables: Mapping[str, Any],
        triggered_by: UUID,
        when: datetime,
    ) -> _Replayed | None:
        """Where a run made on a device must have stopped (#359): the device's walk again,
        with its conditions evaluated here, until the first step it could not run. None
        when what the device sent does not fit the definition."""
        sent = variables.get("steps")
        sent_steps: Mapping[str, Any] = sent if isinstance(sent, Mapping) else {}
        sent_error = variables.get("error")
        steps: dict[str, Any] = {}
        error: dict[str, Any] | None = None
        context = Context(
            service=self,
            run_id=run_id,
            automation_id=automation.id,
            automation_name=automation.name,
            author_id=automation.author_id,
            workspace_id=automation.workspace_id,
            acting_id=triggered_by,
            triggered_by=triggered_by,
            depth=0,
            now=when,
            variables={"trigger": dict(trigger_data), "steps": steps},
        )
        definition: list[Any] = automation.steps
        cursor: list[dict[str, Any]] = [{"path": [], "i": 0, "attempts": 0}]
        while cursor:
            frame = cursor[-1]
            items = _steps_at(definition, frame["path"])
            if frame["i"] >= len(items):
                cursor.pop()
                continue
            index = frame["i"]
            step = items[index]
            if step.get("type") == "if":
                try:
                    result = await self._condition(
                        context, step.get("condition") or {"all": []}, automation.id, device=True
                    )
                except _NeedsServer:
                    return _Replayed(cursor, steps, error)
                except StepError:
                    return None
                frame["i"] = index + 1
                branch = "then" if result else "else"
                cursor.append({"path": [*frame["path"], index, branch], "i": 0, "attempts": 0})
                continue
            entry = self.registry.actions.get(step.get("action", ""))
            output = sent_steps.get(step["id"])
            if entry is None or entry.where == "server" or entry.id not in DEVICE_OUTPUTS:
                return _Replayed(cursor, steps, error)
            if isinstance(output, Mapping):
                kept = await self._device_outputs(automation, entry.id, output, triggered_by)
                if kept is None:
                    return None
                steps[step["id"]] = kept
                frame["i"] = index + 1
                continue
            if (
                isinstance(sent_error, Mapping)
                and sent_error.get("step") == step["id"]
                and step.get("catch")
            ):
                error = {"message": str(sent_error.get("message", "")), "step": step["id"]}
                context.variables["error"] = error
                frame["i"] = index + 1
                cursor.append({"path": [*frame["path"], index, "catch"], "i": 0, "attempts": 0})
                continue
            # Neither an output nor a handled failure: the device stopped before it.
            return _Replayed(cursor, steps, error)
        # The walk ends here: the device had nothing left for the server.
        return None

    async def _device_outputs(
        self,
        automation: AutomationInfo,
        action: str,
        output: Mapping[str, Any],
        user_id: UUID,
    ) -> dict[str, Any] | None:
        """The outputs a device sent for one of its steps, as far as they can be believed
        (#374): only those its action gives on a device, and a created page that is new or
        was created by this person in the automation's workspace. None: not believable."""
        kept = {key: output[key] for key in DEVICE_OUTPUTS[action] if key in output}
        if "title" in kept:
            kept["title"] = str(kept["title"])
        if "page_id" in kept:
            try:
                page_id = UUID(str(kept["page_id"]))
            except ValueError:
                return None
            kept["page_id"] = str(page_id)
            if (
                self.pages is not None
                and await self.pages.created_by(automation.workspace_id, page_id, user_id) is False
            ):
                return None
        return kept

    async def _condition(
        self,
        context: Context,
        condition: dict[str, Any],
        automation_id: UUID,
        *,
        device: bool = False,
    ) -> bool:
        """Whether a condition holds. `device`: as the device evaluates it, only comparisons,
        in the same order; any other condition makes it stop (`_NeedsServer`)."""
        if "all" in condition:
            for part in condition["all"]:
                if not await self._condition(context, part, automation_id, device=device):
                    return False
            return True
        if "any" in condition:
            for part in condition["any"]:
                if await self._condition(context, part, automation_id, device=device):
                    return True
            return False
        if device and condition.get("type") != DEVICE_CONDITION:
            raise _NeedsServer
        if "not" in condition:
            return not await self._condition(context, condition["not"], automation_id)
        entry = self.registry.conditions.get(condition.get("type", ""))
        if entry is None or entry.check is None:
            raise StepError(f"The condition “{condition.get('type')}” is not available.")
        await self._require_module(entry.module, context.workspace_id)
        config = {
            key: self.reveal(automation_id, value)
            for key, value in (condition.get("config") or {}).items()
        }
        try:
            filled = resolve(config, context.variables, context.now)
        except TooLong as exc:
            raise StepError(_TOO_MUCH) from exc
        return await entry.check(_door(context, entry.module), filled)

    async def _trigger_allowed(self, automation: AutomationInfo) -> bool:
        """Whether the module of its trigger may still be used in its workspace (#543)."""
        trigger = self.registry.triggers.get(automation.trigger.get("type", ""))
        if trigger is None or trigger.module == CORE or self.module_allowed is None:
            return True
        return await self.module_allowed(trigger.module, automation.workspace_id)

    async def _require_module(self, module: str, workspace_id: UUID) -> None:
        """A permanent failure when a module's entry runs in a workspace the module is no
        longer available in (#543)."""
        if module == CORE or self.module_allowed is None:
            return
        if not await self.module_allowed(module, workspace_id):
            raise StepError(f"The module “{module}” is not available in this workspace.")

    async def _succeeded(self, automation: AutomationInfo) -> None:
        if automation.consecutive_failures:
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(Automation)
                    .where(Automation.id == automation.id)
                    .values(consecutive_failures=0)
                )

    async def _failed(self, automation: AutomationInfo, run: RunInfo) -> None:
        async with self._engine.begin() as conn:
            failures = (
                await conn.execute(
                    update(Automation)
                    .where(Automation.id == automation.id)
                    .values(consecutive_failures=Automation.consecutive_failures + 1)
                    .returning(Automation.consecutive_failures)
                )
            ).scalar_one_or_none()
        await self._report(automation, FAILED, run, "high")
        if failures is not None and failures >= self.limits.failures_to_suspend:
            await self._suspend(automation, "failures")

    async def run_due(self) -> int:
        """Advances every run due now (the runner, and tests), several at a time: a long one
        only holds back those of its workspace and of its author."""
        done = 0
        active: dict[asyncio.Task[None], set[UUID]] = {}
        stopped = False
        try:
            while True:
                while len(active) < PARALLEL_RUNS:
                    taken = await self.take_due(set().union(*active.values()))
                    if taken is None:
                        break
                    run_id, holds = taken
                    active[asyncio.create_task(self._advance_safely(run_id))] = holds
                if not active:
                    return done
                finished, _ = await asyncio.wait(
                    active, timeout=LOOK_AGAIN, return_when=asyncio.FIRST_COMPLETED
                )
                for task in finished:
                    del active[task]
                    done += 1
                    if (error := task.exception()) is not None:
                        logger.error("automations: a run was not advanced", exc_info=error)
        except asyncio.CancelledError:
            stopped = True
            raise
        finally:
            # An error in taking the next run does not stop those under way.
            for task in active if stopped else ():
                task.cancel()
            await asyncio.gather(*active, return_exceptions=True)

    async def _advance_safely(self, run_id: UUID) -> None:
        try:
            await self.advance(run_id)
        except NotFound:
            pass
        except BaseException as exc:
            if not unexpected(exc):
                raise
            logger.exception("automation run %s: unexpected failure", run_id)
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(AutomationRun)
                    .where(AutomationRun.id == run_id)
                    .values(
                        state="failed",
                        error="Unexpected error (see the server log).",
                        finished_at=self.now(),
                        due_at=None,
                    )
                )

    async def suspend_authors_who_left(self, workspace_id: UUID, user_id: UUID) -> int:
        """A member left or lost the role (or the permission, #211) to manage: their
        automations are suspended."""
        if await self.scope(user_id, workspace_id) is not None:
            return 0
        suspended = 0
        for automation in await self.list_for(workspace_id):
            if automation.author_id == user_id and automation.state == "active":
                await self._suspend(automation, "author_left")
                suspended += 1
        return suspended

    async def purge(self) -> int:
        return await purge_runs(self._engine, self.now(), self.limits.retention_days)


async def purge_runs(engine: AsyncEngine, now: datetime, days: int = 90) -> int:
    """Removes the finished runs older than the retention (the worker, daily)."""
    async with engine.begin() as conn:
        result = await conn.execute(
            delete(AutomationRun).where(
                AutomationRun.created_at < now - timedelta(days=days),
                AutomationRun.state.in_(FINISHED),
            )
        )
    return int(getattr(result, "rowcount", 0) or 0)


def _elapsed(started: float) -> int:
    return int((clock_time.monotonic() - started) * 1000)


_TOO_LONG = "The run took longer than allowed."
_TOO_MUCH = "The settings are too long once their variables are filled."
_UNEXPECTED = "Unexpected error (see the server log)."


@dataclass(eq=False)
class _Progress:
    """Where a run stands while `advance` works on it: saved after each step."""

    run_id: UUID
    cursor: list[dict[str, Any]]
    variables: dict[str, Any]
    log: list[Any]
    spent: int

    def record(self, entry: dict[str, Any], started: float, **values: Any) -> None:
        """Logs a step, with the time it took."""
        elapsed = _elapsed(started)
        self.spent += elapsed
        entry.update(values, ms=elapsed)
        self.log.append(entry)


def _actions(steps: list[Any]) -> Iterator[dict[str, Any]]:
    """The action steps of a definition, those of branches and error handlers included."""
    for step in steps:
        if step.get("type") == "action":
            yield step
            yield from _actions(step.get("catch", []))
        elif step.get("type") == "if":
            yield from _actions(step.get("then", []))
            yield from _actions(step.get("else", []))


def _tag(trigger: dict[str, Any], steps: list[Any]) -> None:
    """Marks each config with its step, so that secrets are matched across a save."""
    trigger.setdefault("config", {})["__step"] = ""
    for step in _actions(steps):
        step.setdefault("config", {})["__step"] = step.get("id", "")


def uses_prefix(value: Any, prefix: str) -> bool:
    """Whether a definition refers to an entry whose id starts with `prefix` (a trigger or
    condition `type`, or an `action`)."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("type", "action") and isinstance(item, str) and item.startswith(prefix):
                return True
            if uses_prefix(item, prefix):
                return True
    elif isinstance(value, list):
        return any(uses_prefix(item, prefix) for item in value)
    return False


def _untag(trigger: dict[str, Any], steps: list[Any]) -> None:
    trigger.get("config", {}).pop("__step", None)
    for step in _actions(steps):
        step.get("config", {}).pop("__step", None)


def _reseal(value: Any, box: KeyBox, context: str) -> tuple[Any, int, int]:
    """`value` with its sealed secrets (`{"sealed", "key"}`) sealed again with the current
    master key: (value, sealed again, unreadable)."""
    if isinstance(value, dict):
        if "sealed" in value and "key" in value:
            if value["key"] == box.current_id:
                return value, 0, 0
            try:
                secret = box.open(
                    Sealed(str(value["key"]), base64.b64decode(value["sealed"])), context
                )
            except Unreadable, ValueError:
                return value, 0, 1
            again = box.seal(secret, context)
            return (
                {"sealed": base64.b64encode(again.data).decode("ascii"), "key": again.master_id},
                1,
                0,
            )
        out: dict[str, Any] = {}
        done_total = failed_total = 0
        for key, item in value.items():
            out[key], done, failed = _reseal(item, box, context)
            done_total += done
            failed_total += failed
        return out, done_total, failed_total
    if isinstance(value, list):
        items = [_reseal(item, box, context) for item in value]
        return [i[0] for i in items], sum(i[1] for i in items), sum(i[2] for i in items)
    return value, 0, 0


async def rotate_automation_secrets(engine: AsyncEngine, box: KeyBox) -> tuple[int, int]:
    """Seals the secrets of every automation's trigger and steps again with the current
    master key (#547): (sealed again, unreadable). Their definition date is kept: runs
    started on a device before stay valid."""
    done = failed = 0
    async with engine.begin() as conn:
        rows = (
            await conn.execute(select(Automation.id, Automation.trigger, Automation.steps))
        ).all()
        for row in rows:
            context = f"automation:{row.id}"
            trigger, done_t, failed_t = _reseal(row.trigger, box, context)
            steps, done_s, failed_s = _reseal(row.steps, box, context)
            done += done_t + done_s
            failed += failed_t + failed_s
            if done_t or done_s:
                await conn.execute(
                    update(Automation)
                    .where(Automation.id == row.id)
                    .values(trigger=trigger, steps=steps)
                )
    return done, failed
