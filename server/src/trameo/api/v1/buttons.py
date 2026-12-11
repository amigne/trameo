"""Button blocks that run an automation (#250, ADR 0038).

A button lives in a page's content (`automationButton`, with its `blockId`): the
automation it runs and who may click it, the page's editors (default) or all its readers.
These endpoints are for the people who see the page, not only the workspace's owner: the
state of the button, a click, and the outcome of the run it started.
"""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, status
from pycrdt import XmlFragment
from pydantic import BaseModel

from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.automations import NotFound, Refused
from trameo.automations.service import AutomationInfo
from trameo.blocks.content import fragment_to_json
from trameo.documents.tree import CONTENT

router = APIRouter(tags=["automations"])

BUTTON = "automationButton"
Allowed = Literal["editors", "readers"]


class ButtonOut(BaseModel):
    automation_id: UUID | None
    name: str
    # active, paused, suspended, or missing (deleted, or never chosen).
    state: str
    # Whether the automation can run without a network (#246).
    offline: bool
    can_click: bool
    # Why the person cannot click: no_right, paused, suspended, missing.
    reason: str | None
    can_see_log: bool


class ButtonRunOut(BaseModel):
    id: UUID
    state: str
    reason: str | None
    error: str | None


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "button_not_found", "Button not found")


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
    allowed_here = await rights.can(user_id, page_id, "write" if allowed == "editors" else "read")
    reason: str | None = None
    if automation is None:
        reason = "missing"
    elif not allowed_here:
        reason = "no_right"
    elif automation.state != "active":
        reason = automation.state
    manages = await rights.manages(user_id, page.workspace_id)
    return automation, ButtonOut(
        automation_id=automation.id if automation else None,
        name=automation.name if automation else "",
        state=automation.state if automation else "missing",
        offline=runs_offline(services, automation) if automation else False,
        can_click=reason is None,
        reason=reason,
        can_see_log=manages and automation is not None,
    )


@router.get("/pages/{page_id}/buttons/{block_id}", operation_id="getButton")
async def get_button(
    page_id: UUID, block_id: str, services: ServicesDep, user: CurrentUser
) -> ButtonOut:
    """What a button shows to this person: its automation, whether they can click."""
    return (await _button(services, user.user.id, page_id, block_id))[1]


@router.post(
    "/pages/{page_id}/buttons/{block_id}/run",
    operation_id="runButton",
    status_code=status.HTTP_202_ACCEPTED,
)
async def run_button(
    page_id: UUID, block_id: str, services: ServicesDep, user: CurrentUser
) -> ButtonRunOut:
    """A click: the automation runs with the rights of the person who clicks, with the
    page as its trigger data."""
    automation, button = await _button(services, user.user.id, page_id, block_id)
    if automation is None or not button.can_click:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "button_refused",
            "This button cannot be used.",
            {"reason": button.reason or ""},
        )
    try:
        run = await services.automations.start(
            automation.id,
            {"page_id": str(page_id), "block_id": block_id, "via": "button"},
            triggered_by=user.user.id,
        )
    except Refused as exc:
        raise ApiError(
            status.HTTP_409_CONFLICT, "button_refused", exc.message, {"reason": exc.code}
        ) from exc
    if run is None:  # pragma: no cover - without a key, a run is always recorded
        raise _not_found()
    return ButtonRunOut(id=run.id, state=run.state, reason=run.reason, error=run.error)


@router.get("/pages/{page_id}/buttons/{block_id}/runs/{run_id}", operation_id="getButtonRun")
async def get_button_run(
    page_id: UUID, block_id: str, run_id: UUID, services: ServicesDep, user: CurrentUser
) -> ButtonRunOut:
    """The outcome of a run this person started with the button."""
    automation, _ = await _button(services, user.user.id, page_id, block_id)
    try:
        run = await services.automations.get_run(run_id)
    except NotFound as exc:
        raise _not_found() from exc
    if automation is None or run.automation_id != automation.id or run.triggered_by != user.user.id:
        raise _not_found()
    return ButtonRunOut(id=run.id, state=run.state, reason=run.reason, error=run.error)
