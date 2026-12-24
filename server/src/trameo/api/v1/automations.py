"""Automations of a workspace (#9, ADR 0044): definitions, runs, switches.

Only the workspace's managers (role `manage`) read and change them; instance
administrators hold every automation of a workspace or of the instance.
"""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentAdmin, CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.automations import (
    WEBHOOK_RECEIVED,
    AutomationInfo,
    DefinitionError,
    Draft,
    NotFound,
    Refused,
    RunInfo,
    without_secrets,
)
from trameo.automations.registry import Entry, Setting
from trameo.automations.service import Scope, uses_prefix
from trameo.identity import SessionUser

router = APIRouter(tags=["automations"])


class SettingOut(BaseModel):
    name: str
    kind: str
    label: str
    required: bool
    secret: bool
    choices: list[str]

    @classmethod
    def of(cls, setting: Setting) -> SettingOut:
        return cls(
            name=setting.name,
            kind=setting.kind,
            label=setting.label,
            required=setting.required,
            secret=setting.secret,
            choices=list(setting.choices),
        )


class CatalogEntryOut(BaseModel):
    id: str
    label: str
    description: str
    settings: list[SettingOut]
    outputs: list[str]
    where: Literal["local", "server", "both"]
    # "core" for Trameo's own entries, else the id of the module that adds it.
    module: str

    @classmethod
    def of(cls, entry: Entry) -> CatalogEntryOut:
        return cls(
            id=entry.id,
            label=entry.label,
            description=entry.description,
            settings=[SettingOut.of(s) for s in entry.settings],
            outputs=list(entry.outputs),
            where=entry.where,
            module=entry.module,
        )


class AutomationCatalogOut(BaseModel):
    triggers: list[CatalogEntryOut]
    conditions: list[CatalogEntryOut]
    actions: list[CatalogEntryOut]


class AutomationIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    trigger: dict[str, Any] = Field(description="{type, config}: an entry of the catalog.")
    steps: list[Any] = Field(
        default_factory=list,
        description=(
            "Actions {id, type: 'action', action, config, catch?} and branches "
            "{id, type: 'if', condition, then, else}. Secret settings: {'secret': true} "
            "keeps the stored value."
        ),
    )
    offline_mode: Literal["online", "partial"] = "online"

    def draft(self) -> Draft:
        return Draft(
            name=self.name,
            description=self.description,
            trigger=self.trigger,
            steps=self.steps,
            offline_mode=self.offline_mode,
        )


class AutomationOut(BaseModel):
    id: UUID
    workspace_id: UUID
    name: str
    description: str
    trigger: dict[str, Any]
    steps: list[Any]
    offline_mode: str
    author_id: UUID
    state: Literal["active", "paused", "suspended"]
    suspended_reason: str | None
    consecutive_failures: int
    created_at: datetime
    updated_at: datetime
    last_run: RunOut | None = Field(default=None, description="In the list only.")
    has_hook: bool = Field(default=False, description="Whether it has an incoming webhook URL.")
    button: bool = Field(
        default=False,
        description="Whether a button may start it: its runs act with the clicker's rights.",
    )
    can_manage: bool = Field(
        default=True,
        description="Whether the viewer may change, run, pause or delete it: false for an "
        "automation of another member when the viewer manages only their own (#211); its "
        "trigger then holds only its type, and its steps are left out.",
    )


class RunOut(BaseModel):
    id: UUID
    automation_id: UUID
    trigger_type: str
    triggered_by: UUID | None
    acting_id: UUID
    device: str | None
    depth: int
    parent_run_id: UUID | None
    state: Literal["queued", "running", "waiting", "succeeded", "failed", "stopped", "refused"]
    reason: str | None
    log: list[dict[str, Any]]
    error: str | None
    spent_ms: int
    due_at: datetime | None
    created_at: datetime
    finished_at: datetime | None

    @classmethod
    def of(cls, run: RunInfo) -> RunOut:
        return cls(
            id=run.id,
            automation_id=run.automation_id,
            trigger_type=run.trigger_type,
            triggered_by=run.triggered_by,
            acting_id=run.acting_id,
            device=run.device,
            depth=run.depth,
            parent_run_id=run.parent_run_id,
            state=run.state,  # type: ignore[arg-type]
            reason=run.reason,
            log=run.log,
            error=run.error,
            spent_ms=run.spent_ms,
            due_at=run.due_at,
            created_at=run.created_at,
            finished_at=run.finished_at,
        )


class RunIn(BaseModel):
    data: dict[str, Any] = Field(
        default_factory=dict, description="What the run gets as {{trigger.…}}."
    )


class HookOut(BaseModel):
    url: str = Field(description="The secret URL; shown once, a new one replaces it.")


class HoldsOut(BaseModel):
    instance: bool
    workspaces: list[UUID]


class HoldIn(BaseModel):
    workspace_id: UUID | None = Field(default=None, description="None: the whole instance.")
    held: bool


def _out(
    services: Services,
    automation: AutomationInfo,
    last_run: RunInfo | None = None,
    *,
    viewer: tuple[UUID, Scope] | None = None,
) -> AutomationOut:
    trigger, steps = without_secrets(
        services.automations.registry, automation.trigger, automation.steps
    )
    can_manage = viewer is None or viewer[1] == "all" or viewer[0] == automation.author_id
    if not can_manage:
        # Another member's automation, for one who manages only their own (#211): its kind
        # of trigger, never its settings (webhook addresses and headers, prompts…, #717).
        trigger, steps = {"type": trigger.get("type")}, []
    return AutomationOut(
        id=automation.id,
        workspace_id=automation.workspace_id,
        name=automation.name,
        description=automation.description,
        trigger=trigger,
        steps=steps,
        offline_mode=automation.offline_mode,
        author_id=automation.author_id,
        state=automation.state,  # type: ignore[arg-type]
        suspended_reason=automation.suspended_reason,
        consecutive_failures=automation.consecutive_failures,
        created_at=automation.created_at,
        updated_at=automation.updated_at,
        last_run=RunOut.of(last_run) if last_run is not None else None,
        has_hook=automation.has_hook,
        button=services.automations.personal(automation),
        can_manage=can_manage,
    )


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "automation_not_found", "Automation not found")


async def _check_modules(services: Services, workspace_id: UUID, body: AutomationIn) -> None:
    """Refuses the entries of an extension module limited to other workspaces (#108)."""
    for module in await services.extensions.modules():
        allowed = module.workspace_ids or []
        if not allowed or str(workspace_id) in allowed:
            continue
        prefix = f"x.{module.id}."
        if uses_prefix(body.trigger, prefix) or uses_prefix(body.steps, prefix):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "automation_invalid",
                f"Invalid automation: the module “{module.id}” is not available in this workspace",
                {"where": "module", "message": module.id},
            )


def _invalid(exc: DefinitionError) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "automation_invalid",
        f"Invalid automation: {exc.where}: {exc.message}",
        {"where": exc.where, "message": exc.message},
    )


def _refused(exc: Refused) -> ApiError:
    return ApiError(status.HTTP_409_CONFLICT, exc.code, exc.message)


async def _scope(
    services: Services, user: SessionUser, workspace_id: UUID, missing: ApiError | None = None
) -> Scope:
    """How far the user manages the workspace's automations: 404 for a non-member, 403 for
    a member who neither owns the workspace nor was granted "Manage automations" (#211)."""
    await require(services, user, workspace_id, "read", missing=missing)
    scope = await services.automations.scope(user.user.id, workspace_id)
    if scope is None:
        raise ApiError(
            status.HTTP_403_FORBIDDEN, "role_forbidden", "Action reserved for another role"
        )
    return scope


async def _managed(
    services: Services, user: SessionUser, automation_id: UUID, *, change: bool = True
) -> AutomationInfo:
    """The automation, if the user manages it: 404 for a non-member (told the automation
    does not exist, not its workspace), 403 for a member of another role, or (`change`)
    for an automation of another member when the user manages only their own (#211)."""
    try:
        automation = await services.automations.get(automation_id)
    except NotFound as exc:
        raise _not_found() from exc
    scope = await _scope(services, user, automation.workspace_id, _not_found())
    if change and scope == "own" and automation.author_id != user.user.id:
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "automation_not_yours",
            "You can only change the automations you are the author of",
        )
    return automation


@router.get("/automations/catalog", operation_id="getAutomationCatalog")
async def get_catalog(services: ServicesDep, user: CurrentUser) -> AutomationCatalogOut:
    """The triggers, conditions and actions automations can use."""
    registry = services.automations.registry
    return AutomationCatalogOut(
        triggers=[CatalogEntryOut.of(e) for e in registry.triggers.values()],
        conditions=[CatalogEntryOut.of(e) for e in registry.conditions.values()],
        actions=[CatalogEntryOut.of(e) for e in registry.actions.values()],
    )


@router.get("/workspaces/{workspace_id}/automations", operation_id="listAutomations")
async def list_automations(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> list[AutomationOut]:
    viewer = (user.user.id, await _scope(services, user, workspace_id))
    last = await services.automations.last_runs(workspace_id)
    return [
        _out(services, a, last.get(a.id), viewer=viewer)
        for a in await services.automations.list_for(workspace_id)
    ]


@router.post(
    "/workspaces/{workspace_id}/automations",
    operation_id="createAutomation",
    status_code=status.HTTP_201_CREATED,
)
async def create_automation(
    workspace_id: UUID, body: AutomationIn, services: ServicesDep, user: CurrentUser
) -> AutomationOut:
    await _scope(services, user, workspace_id)
    await _check_modules(services, workspace_id, body)
    try:
        created = await services.automations.create(workspace_id, user.user.id, body.draft())
    except DefinitionError as exc:
        raise _invalid(exc) from exc
    except Refused as exc:
        raise _refused(exc) from exc
    return _out(services, created)


@router.get("/automations/{automation_id}", operation_id="getAutomation")
async def get_automation(
    automation_id: UUID, services: ServicesDep, user: CurrentUser
) -> AutomationOut:
    automation = await _managed(services, user, automation_id, change=False)
    scope = await services.automations.scope(user.user.id, automation.workspace_id)
    return _out(services, automation, viewer=(user.user.id, scope or "own"))


@router.put("/automations/{automation_id}", operation_id="updateAutomation")
async def update_automation(
    automation_id: UUID, body: AutomationIn, services: ServicesDep, user: CurrentUser
) -> AutomationOut:
    current = await _managed(services, user, automation_id)
    await _check_modules(services, current.workspace_id, body)
    try:
        return _out(
            services,
            await services.automations.update(automation_id, body.draft(), user.user.id),
        )
    except DefinitionError as exc:
        raise _invalid(exc) from exc
    except Refused as exc:
        raise _refused(exc) from exc
    except NotFound as exc:
        raise _not_found() from exc


@router.delete(
    "/automations/{automation_id}",
    operation_id="deleteAutomation",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_automation(automation_id: UUID, services: ServicesDep, user: CurrentUser) -> None:
    await _managed(services, user, automation_id)
    await services.automations.delete(automation_id)


@router.post("/automations/{automation_id}/pause", operation_id="pauseAutomation")
async def pause_automation(
    automation_id: UUID, services: ServicesDep, user: CurrentUser
) -> AutomationOut:
    await _managed(services, user, automation_id)
    return _out(services, await services.automations.pause(automation_id))


@router.post("/automations/{automation_id}/resume", operation_id="resumeAutomation")
async def resume_automation(
    automation_id: UUID, services: ServicesDep, user: CurrentUser
) -> AutomationOut:
    """Active again after a pause or a suspension, its failures forgotten."""
    await _managed(services, user, automation_id)
    try:
        return _out(services, await services.automations.resume(automation_id))
    except Refused as exc:
        raise _refused(exc) from exc


@router.post("/automations/{automation_id}/reassign", operation_id="reassignAutomation")
async def reassign_automation(
    automation_id: UUID, services: ServicesDep, user: CurrentUser
) -> AutomationOut:
    """The user becomes the author: runs without a person behind them act with their
    rights. The automation is active again."""
    await _managed(services, user, automation_id)
    return _out(services, await services.automations.reassign(automation_id, user.user.id))


@router.post(
    "/automations/{automation_id}/run",
    operation_id="runAutomation",
    status_code=status.HTTP_202_ACCEPTED,
)
async def run_automation(
    automation_id: UUID, services: ServicesDep, user: CurrentUser, body: RunIn | None = None
) -> RunOut:
    """“Run now”: a run with the user behind it. A run that cannot start is returned
    `refused` (paused, held, over its rate) or `stopped`, with the reason."""
    await _managed(services, user, automation_id)
    try:
        run = await services.automations.start(
            automation_id, (body or RunIn()).data, triggered_by=user.user.id, in_person=True
        )
    except Refused as exc:
        raise _refused(exc) from exc
    if run is None:  # pragma: no cover - only a change (with a key) can start nothing
        raise HTTPException(status.HTTP_409_CONFLICT, "Already run.")
    return RunOut.of(run)


@router.post("/automations/{automation_id}/hook", operation_id="newAutomationHook")
async def new_hook(
    automation_id: UUID, request: Request, services: ServicesDep, user: CurrentUser
) -> HookOut:
    """A new secret URL for an automation started by an incoming webhook (#215); the
    previous URL stops working."""
    automation = await _managed(services, user, automation_id)
    if automation.trigger.get("type") != WEBHOOK_RECEIVED:
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "automation_not_hook",
            "This automation is not started by an incoming webhook",
        )
    secret = await services.automations.new_hook(automation_id)
    base = (services.settings.public_url or str(request.base_url)).rstrip("/")
    return HookOut(url=f"{base}/api/v1/hooks/{secret}")


@router.get("/automations/{automation_id}/runs", operation_id="listAutomationRuns")
async def list_runs(
    automation_id: UUID, services: ServicesDep, user: CurrentUser, limit: int = 50
) -> list[RunOut]:
    # A run holds what the automation did (its log and outputs): only its own manager or an
    # owner reads it, not a manager of only their own automations (#680).
    await _managed(services, user, automation_id)
    runs = await services.automations.runs(automation_id, max(1, min(limit, 200)))
    return [RunOut.of(r) for r in runs]


@router.get("/automations/{automation_id}/runs/{run_id}", operation_id="getAutomationRun")
async def get_run(
    automation_id: UUID, run_id: UUID, services: ServicesDep, user: CurrentUser
) -> RunOut:
    await _managed(services, user, automation_id)
    try:
        run = await services.automations.get_run(run_id)
    except NotFound as exc:
        raise ApiError(status.HTTP_404_NOT_FOUND, "run_not_found", "Run not found") from exc
    if run.automation_id != automation_id:
        raise ApiError(status.HTTP_404_NOT_FOUND, "run_not_found", "Run not found")
    return RunOut.of(run)


def _holds(scopes: list[str]) -> HoldsOut:
    workspaces: list[UUID] = []
    for scope in scopes:
        try:
            workspaces.append(UUID(scope))
        except ValueError:
            continue
    return HoldsOut(instance="instance" in scopes, workspaces=workspaces)


@router.get("/admin/automations/holds", operation_id="getAutomationHolds")
async def get_holds(services: ServicesDep, admin: CurrentAdmin) -> HoldsOut:
    return _holds(await services.automations.holds())


@router.put("/admin/automations/holds", operation_id="setAutomationHold")
async def set_hold(body: HoldIn, services: ServicesDep, admin: CurrentAdmin) -> HoldsOut:
    """Holds or releases every automation of a workspace, or of the instance."""
    return _holds(await services.automations.set_hold(body.workspace_id, body.held, admin.user.id))


AutomationOut.model_rebuild()
