"""Trameo's own triggers, conditions and actions of the engine (ADR 0044).

The other triggers and actions come with #247 to #249, #214, #215 and #97.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from trameo.automations.registry import (
    Action,
    Condition,
    Registry,
    Setting,
    StepError,
    Trigger,
    add_modules,
    installed_modules,
)
from trameo.automations.schedules import EVERY, WEEKDAYS, WHEN
from trameo.core.notify import Event

if TYPE_CHECKING:
    from trameo.automations.service import Context

MANUAL = "core.manual"
COMPARE = "core.compare"
PAGE_CREATED = "core.page_created"
PROPERTY_CHANGED = "core.property_changed"
NOTIFY = "core.notify"
WEBHOOK_RECEIVED = "core.webhook_received"
SCHEDULE = "core.schedule"
DATE_REACHED = "core.date_reached"
HOOK_CHECKS = ("url", "signature", "token")
NOTIFY_EVENT = "automations.notify"

OPERATORS = ("equals", "differs", "contains", "empty", "not_empty", "greater", "less")
SEVERITIES = ("low", "normal", "high", "urgent")


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(_text(v) for v in value)
    return str(value)


def compare(left: Any, operator: str, right: Any) -> bool:
    match operator:
        case "empty":
            return left in (None, "", [], {})
        case "not_empty":
            return left not in (None, "", [], {})
        case "contains":
            if isinstance(left, list):
                return right in left or _text(right) in [_text(v) for v in left]
            return _text(right).casefold() in _text(left).casefold()
        case "greater" | "less":
            a, b = _number(left), _number(right)
            if a is None or b is None:
                a_text, b_text = _text(left), _text(right)
                return a_text > b_text if operator == "greater" else a_text < b_text
            return a > b if operator == "greater" else a < b
        case "differs":
            return not compare(left, "equals", right)
        case _:
            if left == right:
                return True
            a, b = _number(left), _number(right)
            if a is not None and b is not None:
                return a == b
            return _text(left) == _text(right)


async def _compare(context: Context, config: dict[str, Any]) -> bool:
    return compare(config.get("left"), str(config.get("operator") or "equals"), config.get("right"))


async def _notify(context: Context, config: dict[str, Any]) -> dict[str, Any]:
    members = set(await context.service.rights.members(context.workspace_id))
    wanted: list[UUID] = []
    for raw in config.get("to") or []:
        if raw == "author":
            wanted.append(context.author_id)
        elif raw == "trigger":
            if context.triggered_by is not None:
                wanted.append(context.triggered_by)
        else:
            try:
                wanted.append(UUID(str(raw)))
            except ValueError:
                continue
    recipients = [u for u in dict.fromkeys(wanted) if u in members]
    if not recipients:
        raise StepError("Nobody to notify among the members of the workspace.")
    page_id: UUID | None = None
    if config.get("page"):
        try:
            page_id = UUID(str(config["page"]))
        except ValueError as exc:
            raise StepError("The page to link is not valid.") from exc
        await context.require_page(page_id, "read")
    severity = str(config.get("severity") or "normal")
    made = await context.notify(
        [
            Event(
                NOTIFY_EVENT,
                recipients,
                severity=severity if severity in SEVERITIES else "normal",  # type: ignore[arg-type]
                page_id=page_id,
                payload={
                    "title": str(config.get("title") or "")[:200],
                    "message": str(config.get("message") or "")[:2000],
                    "name": context.automation_name,
                    "automation_id": str(context.automation_id),
                    "workspace_id": str(context.workspace_id),
                },
                dedup_key=f"{context.run_id}:{uuid4()}",
            )
        ]
    )
    return {"sent": made}


def _same(expected: object, value: object) -> bool:
    """Whether a value (a list: one of its items) is the expected one, case ignored."""
    wanted = str(expected).strip().casefold()
    if isinstance(value, list):
        return any(_same(expected, item) for item in value)
    return value is not None and str(value).strip().casefold() == wanted


def _page_created(config: dict[str, Any], data: Mapping[str, Any]) -> bool:
    folder = str(config.get("folder") or "")
    if not folder:
        return True
    if config.get("subfolders") is True:
        return folder in (data.get("ancestors") or [])
    return data.get("parent_id") == folder


def _property_changed(config: dict[str, Any], data: Mapping[str, Any]) -> bool:
    wanted = str(config.get("property") or "").strip()
    if not wanted:
        return False
    if wanted != data.get("property_id") and not _same(wanted, data.get("property")):
        return False
    folder = str(config.get("folder") or "")
    if folder and folder not in (data.get("ancestors") or []):
        return False
    for key in ("from", "to"):
        expected = config.get(key)
        if expected not in (None, "") and not _same(
            expected, data.get("before" if key == "from" else "after")
        ):
            return False
    return True


def full_registry() -> Registry:
    """Trameo's entries, then those of the installed modules (#226)."""
    registry = core_registry()
    add_modules(registry, installed_modules())
    return registry


def core_registry() -> Registry:
    registry = Registry()
    registry.add_trigger(
        Trigger(
            MANUAL,
            "Run manually",
            "Started by a person: “Run now”, or a button (#250).",
            where="both",
            personal=True,
        )
    )
    registry.add_trigger(
        Trigger(
            PAGE_CREATED,
            "Page created",
            "A page is created in the workspace, or in a given folder.",
            settings=(
                Setting("folder", "page", "In the folder"),
                Setting("subfolders", "boolean", "Including its subfolders"),
            ),
            outputs=("page_id", "title", "parent_id", "kind"),
            where="both",
            personal=True,
            matches=_page_created,
        )
    )
    registry.add_trigger(
        Trigger(
            PROPERTY_CHANGED,
            "Property changed",
            "A property of a page or a database row changes, optionally from or to a value.",
            settings=(
                Setting("property", "property", "Property", required=True),
                Setting("from", "any", "From"),
                Setting("to", "any", "To"),
                Setting("folder", "page", "In the folder"),
            ),
            outputs=("page_id", "title", "property_id", "property", "before", "after"),
            where="both",
            personal=True,
            matches=_property_changed,
        )
    )
    zone = Setting("time_zone", "text", "Time zone", variables=False)
    registry.add_trigger(
        Trigger(
            SCHEDULE,
            "Schedule",
            "Every day, week or month at a set time, or following a cron expression.",
            settings=(
                Setting("every", "choice", "Every", required=True, choices=EVERY),
                Setting("time", "text", "Time", variables=False),
                Setting("weekday", "choice", "Day of the week", choices=WEEKDAYS),
                Setting("day", "number", "Day of the month"),
                Setting("cron", "text", "Cron expression", variables=False),
                zone,
            ),
            outputs=("scheduled_at",),
            where="server",
            # No person is behind it: the run acts with its author's rights (#248).
            personal=False,
        )
    )
    registry.add_trigger(
        Trigger(
            DATE_REACHED,
            "Date reached",
            "A date property of a page or a database row reaches a moment: the same day, "
            "or some days before or after.",
            settings=(
                Setting("property", "property", "Property", required=True),
                Setting("when", "choice", "When", choices=WHEN),
                Setting("days", "number", "Days"),
                Setting("time", "text", "Time", variables=False),
                Setting("folder", "page", "In the folder"),
                zone,
            ),
            outputs=("page_id", "title", "property", "date"),
            where="server",
            personal=False,
        )
    )
    registry.add_trigger(
        Trigger(
            WEBHOOK_RECEIVED,
            "Incoming webhook",
            "Another service calls the automation's secret URL; its JSON body becomes the "
            "trigger's data.",
            settings=(
                Setting("check", "choice", "Check", choices=HOOK_CHECKS),
                Setting("secret", "text", "Signing secret", secret=True, variables=False),
            ),
            outputs=("body", "query"),
            where="server",
            # No person is behind the call: the run acts with its author's rights.
            personal=False,
        )
    )
    registry.add_condition(
        Condition(
            COMPARE,
            "Compare",
            "Compares two values.",
            settings=(
                Setting("left", "any", "Value"),
                Setting("operator", "choice", "Operator", required=True, choices=OPERATORS),
                Setting("right", "any", "Compared with"),
            ),
            where="both",
            check=_compare,
        )
    )
    registry.add_action(
        Action(
            NOTIFY,
            "Send a notification",
            "Notifies members of the workspace, on the channels they chose.",
            settings=(
                Setting("to", "members", "Recipients", required=True),
                Setting("title", "text", "Title", required=True),
                Setting("message", "text", "Message"),
                Setting("severity", "choice", "Severity", choices=SEVERITIES),
                Setting("page", "page", "Page"),
            ),
            outputs=("sent",),
            where="server",
            run=_notify,
        )
    )
    return registry
