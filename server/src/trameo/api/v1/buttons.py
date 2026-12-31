"""Button blocks that run an automation (#250, ADR 0044).

A button lives in a page's content (`automationButton`, with its `blockId`): the
automation it runs and who may click it, the page's editors (default) or all its readers.
These endpoints are for the people who see the page, not only the workspace's owner: the
state of the button, a click, and the outcome of the run it started.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Annotated, Any, Literal, TypeGuard
from uuid import UUID

from fastapi import APIRouter, Path, status
from pycrdt import Doc, XmlFragment
from pydantic import BaseModel, Field, field_validator

from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, RateLimiter, ServicesDep
from trameo.api.values import Moment
from trameo.automations import NotFound, Refused, without_secrets
from trameo.automations.service import AutomationInfo, RunInfo
from trameo.blocks.content import fragment_to_json
from trameo.documents.tree import CONTENT

router = APIRouter(tags=["automations"])

logger = logging.getLogger(__name__)

BUTTON = "automationButton"
# The log and the variables a device may send for one run.
MAX_DEVICE_STATE = 256 * 1024
# Runs a device sends at a reconnection, per account: a backlog, never a flood (#743).
device_run_limiter = RateLimiter(limit=120, window=60)
# Clicks, and buttons linked to an automation.
click_limiter = RateLimiter(limit=60, window=60)
link_limiter = RateLimiter(limit=60, window=60)
Allowed = Literal["editors", "readers"]


class ButtonDefinition(BaseModel):
    """What a device needs to run the automation without a network (#246): its steps,
    secrets left out, and the actions it can run itself."""

    steps: list[Any]
    offline_mode: str
    updated_at: datetime
    local_actions: list[str]


class ButtonOut(BaseModel):
    automation_id: UUID | None
    name: str
    # active, paused, suspended, or missing (deleted, or never chosen).
    state: str
    # Whether the automation can run without a network (#246).
    offline: bool
    can_click: bool
    # Why the person cannot click: no_right, paused, suspended, missing, not_a_button,
    # not_linked (its automation is to be chosen again).
    reason: str | None
    # Copied from another page, or its automation written back after another choice: the
    # person is asked before it runs, with the name of the automation, whatever its label.
    confirm: bool
    can_see_log: bool
    # For a person who can click (#246).
    definition: ButtonDefinition | None = None


class DeviceRunIn(BaseModel):
    """A run made on a device without a network (#246), sent at the reconnection."""

    id: UUID = Field(description="Chosen by the device: sent again, it is not recorded twice.")
    device: str = Field(max_length=200)
    started_at: Moment

    @field_validator("device")
    @classmethod
    def _clean_device(cls, value: str) -> str:
        """The device name is shown in the run log: keep it to one plain line, so a chosen
        name cannot carry control characters or run over several lines (#750)."""
        collapsed = " ".join(value.split())
        return "".join(ch for ch in collapsed if ch.isprintable())[:200]

    definition_at: Moment = Field(description="`updated_at` of the definition it ran.")
    finished: bool = Field(description="Done on the device; otherwise the server continues.")
    failed: bool = False
    error: str | None = Field(default=None, max_length=2000)
    log: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    cursor: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    variables: dict[str, Any] = Field(default_factory=dict)


class ButtonRunOut(BaseModel):
    id: UUID
    state: str
    reason: str | None
    error: str | None


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "button_not_found", "Button not found")


def _run_out(run: RunInfo, button: ButtonOut) -> ButtonRunOut:
    """The outcome for the person who clicked: whether it failed, not why. The detailed
    error can tell what the automation does or which pages it touches, so only someone who
    can see the run log (a manager) gets it here; the log keeps the details (#732)."""
    return ButtonRunOut(
        id=run.id,
        state=run.state,
        reason=run.reason,
        error=run.error if button.can_see_log else None,
    )


def _find(node: Any, block_id: str) -> dict[str, Any] | None:
    if isinstance(node, dict):
        attrs = node.get("attrs") or {}
        if node.get("type") == BUTTON and attrs.get("blockId") == block_id:
            return dict(attrs)
        for child in node.get("content") or []:
            found = _find(child, block_id)
            if found is not None:
                return found
    return None


def _device_steps(services: Services, steps: list[Any]) -> list[Any]:
    """What a device needs of the steps to run its part offline: the settings of the steps
    only the server runs are left out (webhook addresses and headers, prompts…, #725)."""
    actions = services.automations.registry.actions
    out: list[Any] = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        step = dict(step)
        if step.get("type") == "if":
            step["then"] = _device_steps(services, step.get("then") or [])
            step["else"] = _device_steps(services, step.get("else") or [])
        else:
            entry = actions.get(str(step.get("action", "")))
            if entry is None or entry.where == "server":
                step["config"] = {}
            if step.get("catch"):
                step["catch"] = _device_steps(services, step["catch"])
        out.append(step)
    return out


def runs_offline(services: Services, automation: AutomationInfo) -> bool:
    """All its actions can run on a device, or the mixed ones may run there (#246)."""
    actions = services.automations.registry.actions
    places: set[str] = set()

    def walk(steps: list[Any]) -> None:
        for step in steps:
            if step.get("type") == "if":
                walk(step.get("then") or [])
                walk(step.get("else") or [])
                continue
            entry = actions.get(step.get("action", ""))
            places.add("server" if entry is None or entry.where == "server" else "device")
            walk(step.get("catch") or [])

    walk(automation.steps)
    if "server" not in places:
        return True
    return "device" in places and automation.offline_mode == "partial"


async def _button(
    services: Services, user_id: UUID, page_id: UUID, block_id: str
) -> tuple[AutomationInfo | None, ButtonOut]:
    rights = services.automations.rights
    page = await services.documents.get_page(page_id)
    if page is None or not await rights.can(user_id, page_id, "read"):
        raise _not_found()
    doc = await services.load_doc(str(page_id))
    attrs = _find(fragment_to_json(doc.get(CONTENT, type=XmlFragment)), block_id)
    if attrs is None:
        raise _not_found()
    allowed: Allowed = "readers" if attrs.get("allow") == "readers" else "editors"
    automation: AutomationInfo | None = None
    try:
        automation = await services.automations.get(UUID(str(attrs.get("automation"))))
    except NotFound, ValueError:
        automation = None
    if automation is not None and automation.workspace_id != page.workspace_id:
        automation = None
    linked, home = (
        await services.automations.button_link(automation, block_id)
        if automation is not None
        else (False, None)
    )
    allowed_here = await rights.can(user_id, page_id, "write" if allowed == "editors" else "read")
    reason: str | None = None
    if automation is None:
        reason = "missing"
    elif not services.automations.personal(automation):
        # Its runs would act with its author's rights, not the clicker's (#467).
        reason = "not_a_button"
    elif not linked:
        reason = "not_linked"
    elif not allowed_here:
        reason = "no_right"
    elif automation.state != "active":
        reason = automation.state
    manages = await rights.manages(user_id, page.workspace_id)
    definition: ButtonDefinition | None = None
    if (
        automation is not None
        and reason is None
        and (automation.offline_mode == "partial" or runs_offline(services, automation))
    ):
        registry = services.automations.registry
        _, steps = without_secrets(registry, automation.trigger, automation.steps)
        definition = ButtonDefinition(
            steps=_device_steps(services, steps),
            offline_mode=automation.offline_mode,
            updated_at=automation.updated_at,
            local_actions=sorted(
                entry.id for entry in registry.actions.values() if entry.where != "server"
            ),
        )
    return automation, ButtonOut(
        automation_id=automation.id if automation else None,
        name=automation.name if automation else "",
        state=automation.state if automation else "missing",
        offline=runs_offline(services, automation) if automation else False,
        can_click=reason is None,
        reason=reason,
        confirm=automation is not None and home != page_id,
        can_see_log=manages and automation is not None,
        definition=definition,
    )


@router.get("/pages/{page_id}/buttons/{block_id}", operation_id="getButton")
async def get_button(
    page_id: UUID, block_id: str, services: ServicesDep, user: CurrentUser
) -> ButtonOut:
    """What a button shows to this person: its automation, whether they can click."""
    return (await _button(services, user.user.id, page_id, block_id))[1]


class ButtonLinkIn(BaseModel):
    automation_id: UUID | None = Field(description="None: the button runs nothing any more.")


@router.put(
    "/pages/{page_id}/buttons/{block_id}/automation",
    operation_id="linkButton",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def link_button(
    page_id: UUID,
    block_id: Annotated[str, Path(min_length=1, max_length=64)],
    body: ButtonLinkIn,
    services: ServicesDep,
    user: CurrentUser,
) -> None:
    """Chooses the automation a button runs, among those the person manages. The device
    then writes it in the page."""
    _limited(link_limiter, user.user.id)
    rights = services.automations.rights
    page = await services.documents.get_page(page_id) if _is_block_id(block_id) else None
    if page is None or not await rights.can(user.user.id, page_id, "write"):
        raise _not_found()
    if body.automation_id is None:
        await services.automations.unlink_button(block_id, page_id)
        return
    try:
        automation = await services.automations.get(body.automation_id)
    except NotFound:
        raise _not_found() from None
    if automation.workspace_id != page.workspace_id:
        raise _not_found()
    scope = await services.automations.scope(user.user.id, automation.workspace_id)
    if scope is None or (scope == "own" and automation.author_id != user.user.id):
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "automation_not_yours",
            "You can only change the automations you are the author of",
        )
    await services.automations.link_button(automation.id, block_id, user.user.id, page_id)


def _limited(limiter: RateLimiter, user_id: UUID) -> None:
    if limiter.attempt(f"user:{user_id}") is None:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_requests",
            "Too many requests: try again in a moment",
        )


def _is_block_id(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and 0 < len(value) <= 64 and value.isprintable()


def _placed_in(doc: Doc[Any], automations: set[str]) -> set[tuple[UUID, str]]:
    found: set[tuple[UUID, str]] = set()
    nodes: list[Any] = [fragment_to_json(doc.get(CONTENT, type=XmlFragment))]
    while nodes:
        node = nodes.pop()
        attrs = node.get("attrs") or {}
        # Written by devices: of any type.
        block, target = attrs.get("blockId"), attrs.get("automation")
        if (
            node.get("type") == BUTTON
            and isinstance(target, str)
            and target in automations
            and _is_block_id(block)
        ):
            found.add((UUID(target), block))
        nodes.extend(c for c in node.get("content") or [] if isinstance(c, dict))
    return found


async def list_placed_buttons(services: Services) -> None:
    """The buttons already in the pages when the instance gets 0.4.3, recorded once: they
    keep working until their automation is edited."""
    if await services.automations.buttons_listed():
        return
    automations = {str(i) for i in await services.automations.ids()}
    # In several pages, nobody knows which is the first: None.
    found: dict[tuple[UUID, str], UUID | None] = {}
    if automations:
        stored = await services.store.stored_doc_ids()
        for doc_id in await services.store.mentioning(stored, sorted(automations)):
            try:
                doc = (await services.store.load(doc_id)).doc
                for button in _placed_in(doc, automations):
                    found[button] = None if button in found else UUID(doc_id)
            except Exception:
                # Whatever a page holds, the instance starts.
                logger.exception("buttons of %s cannot be listed", doc_id)
    await services.automations.list_buttons(found)
    if found:
        logger.info("%d button(s) recorded with their automation", len(found))


@router.post(
    "/pages/{page_id}/buttons/{block_id}/run",
    operation_id="runButton",
    status_code=status.HTTP_202_ACCEPTED,
)
async def run_button(
    page_id: UUID,
    block_id: str,
    services: ServicesDep,
    user: CurrentUser,
    confirmed: UUID | None = None,
) -> ButtonRunOut:
    """A click: the automation runs with the rights of the person who clicks, with the
    page as its trigger data. `confirmed`: the automation they were
    asked about first (`confirm`)."""
    _limited(click_limiter, user.user.id)
    automation, button = await _button(services, user.user.id, page_id, block_id)
    if automation is None or not button.can_click:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "button_refused",
            "This button cannot be used.",
            {"reason": button.reason or ""},
        )
    if button.confirm and confirmed != automation.id:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "button_unconfirmed",
            "Confirm to run the automation of this button",
        )
    try:
        run = await services.automations.start(
            automation.id,
            {"page_id": str(page_id), "block_id": block_id, "via": "button"},
            triggered_by=user.user.id,
            # Checked again where the run starts: its trigger may have changed since (#525).
            personal_only=True,
        )
    except Refused as exc:
        raise ApiError(
            status.HTTP_409_CONFLICT, "button_refused", exc.message, {"reason": exc.code}
        ) from exc
    if run is None:  # pragma: no cover - without a key, a run is always recorded
        raise _not_found()
    return _run_out(run, button)


@router.post(
    "/pages/{page_id}/buttons/{block_id}/device-runs",
    operation_id="sendButtonDeviceRun",
    status_code=status.HTTP_201_CREATED,
)
async def send_device_run(
    page_id: UUID, block_id: str, body: DeviceRunIn, services: ServicesDep, user: CurrentUser
) -> ButtonRunOut:
    """A click made without a network (#246): the run as the device made it, recorded in
    the log, and continued here when the device stopped at a step that needs the server.
    The person must still be allowed to click; the device asked them first when needed."""
    automation, button = await _button(services, user.user.id, page_id, block_id)
    if automation is None or not button.can_click:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "button_refused",
            "This button cannot be used.",
            {"reason": button.reason or ""},
        )
    if device_run_limiter.attempt(f"user:{user.user.id}") is None:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_requests",
            "Too many runs sent: try again in a moment",
        )
    if button.definition is None:
        # Its automation never runs on a device: no run comes from one (#730).
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "button_refused",
            "This button cannot be used.",
            {"reason": "online_only"},
        )
    if len(json.dumps(body.variables)) > MAX_DEVICE_STATE or len(json.dumps(body.log)) > (
        MAX_DEVICE_STATE
    ):
        raise ApiError(status.HTTP_413_CONTENT_TOO_LARGE, "device_run_too_large", "Run too large")
    run, _ = await services.automations.record_device_run(
        automation.id,
        body.id,
        {"page_id": str(page_id), "block_id": block_id, "via": "button"},
        user.user.id,
        device=body.device,
        started_at=body.started_at,
        definition_at=body.definition_at,
        finished=body.finished,
        failed=body.failed,
        log=body.log,
        cursor=body.cursor,
        variables=body.variables,
        error=body.error,
    )
    if run.automation_id != automation.id or run.triggered_by != user.user.id:
        # An id already used by another run.
        raise ApiError(status.HTTP_409_CONFLICT, "device_run_conflict", "Run id already used")
    return _run_out(run, button)


@router.get("/pages/{page_id}/buttons/{block_id}/runs/{run_id}", operation_id="getButtonRun")
async def get_button_run(
    page_id: UUID, block_id: str, run_id: UUID, services: ServicesDep, user: CurrentUser
) -> ButtonRunOut:
    """The outcome of a run this person started with the button."""
    automation, button = await _button(services, user.user.id, page_id, block_id)
    try:
        run = await services.automations.get_run(run_id)
    except NotFound as exc:
        raise _not_found() from exc
    if automation is None or run.automation_id != automation.id or run.triggered_by != user.user.id:
        raise _not_found()
    return _run_out(run, button)
