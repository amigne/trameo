"""Extension modules (#108, ADR 0050).

Administrators of the instance install, update, configure and remove modules (`/admin/
modules`): only them, never the owners of a workspace. The devices read the list of modules
to load and their files (`/modules`), served by Trameo itself so that the strict CSP still
holds; a file's address carries the package's checksum, so it never changes.
"""

import asyncio
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Body, Request, Response, status
from pydantic import BaseModel, Field

from trameo.api.errors import ApiError
from trameo.api.security import CurrentAdmin, OptionalUser, ServicesDep
from trameo.plugins.loader import ACTIVATION
from trameo.plugins.models import ExtensionModule
from trameo.plugins.service import ExtensionError, Inspection, manifest_json

admin_router = APIRouter(prefix="/admin/modules", tags=["admin"])
router = APIRouter(prefix="/modules", tags=["modules"])

_CODES = {
    "not_found": status.HTTP_404_NOT_FOUND,
    "too_large": status.HTTP_413_CONTENT_TOO_LARGE,
    "conflict": status.HTTP_409_CONFLICT,
    "already_installed": status.HTTP_409_CONFLICT,
}


def _error(exc: ExtensionError) -> ApiError:
    return ApiError(_CODES.get(exc.code, status.HTTP_400_BAD_REQUEST), exc.code, str(exc))


class Contributions(BaseModel):
    blocks: list[str] = []
    marks: list[str] = []
    triggers: list[str] = []
    conditions: list[str] = []
    actions: list[str] = []


class ManifestOut(BaseModel):
    id: str
    name: str
    version: str
    author: str
    source: str
    license: str
    description: str
    api: str
    client: bool
    server: bool
    contributes: Contributions
    permissions: list[str]


class InspectionOut(BaseModel):
    manifest: ManifestOut
    sha256: str
    size: int
    # "trusted", "unknown" or "none".
    signature: str
    signer: str | None
    # Imports of Trameo's code outside the module API.
    warnings: list[str]
    installed_version: str | None
    added_permissions: list[str]


class ModuleOut(BaseModel):
    id: str
    name: str
    version: str
    author: str
    source: str
    license: str
    description: str
    sha256: str
    size: int
    signature: str
    signer: str | None
    permissions: list[str]
    contributes: Contributions
    enabled: bool
    # Empty: the whole instance.
    workspace_ids: list[UUID]
    installed_at: datetime
    updated_at: datetime
    # "ok", "restart", "disabled", "safe_mode", "checksum", "missing" or "unreadable".
    status: str


class ModulesOut(BaseModel):
    safe_mode: bool
    modules: list[ModuleOut]


class EventOut(BaseModel):
    at: datetime
    module_id: str
    action: str
    actor: str | None
    version: str | None
    sha256: str | None
    details: dict[str, Any]


class WorkspaceRef(BaseModel):
    id: UUID
    name: str


class UrlIn(BaseModel):
    url: str = Field(max_length=2000)


class InstallIn(BaseModel):
    sha256: str = Field(min_length=64, max_length=64)
    # The module's id, typed by the administrator.
    confirm: str = Field(max_length=40)


class ConfigureIn(BaseModel):
    enabled: bool | None = None
    workspace_ids: list[UUID] | None = None


class RemoveIn(BaseModel):
    confirm: str = Field(max_length=40)


def _manifest(data: dict[str, Any]) -> ManifestOut:
    return ManifestOut(
        id=data["id"],
        name=data["name"],
        version=data["version"],
        author=data["author"],
        source=data["source"],
        license=data["license"],
        description=data.get("description") or "",
        api=data["api"],
        client=bool(data.get("client")),
        server=bool(data.get("wheels")),
        contributes=Contributions(**(data.get("contributes") or {})),
        permissions=list(data.get("permissions") or []),
    )


def _inspection(found: Inspection) -> InspectionOut:
    package = found.package
    return InspectionOut(
        manifest=_manifest(manifest_json(package)),
        sha256=package.sha256,
        size=package.size,
        signature=package.signature.status,
        signer=package.signature.key,
        warnings=list(package.warnings),
        installed_version=found.installed_version,
        added_permissions=list(found.added_permissions),
    )


def _module(row: ExtensionModule, state: str) -> ModuleOut:
    manifest = row.manifest or {}
    return ModuleOut(
        id=row.id,
        name=row.name,
        version=row.version,
        author=row.author,
        source=row.source,
        license=row.license,
        description=row.description,
        sha256=row.sha256,
        size=row.size,
        signature=row.signature,
        signer=row.signer,
        permissions=list(row.permissions or []),
        contributes=Contributions(**(manifest.get("contributes") or {})),
        enabled=row.enabled,
        workspace_ids=[UUID(w) for w in row.workspace_ids or []],
        installed_at=row.installed_at,
        updated_at=row.updated_at,
        status=state,
    )


@admin_router.get("", operation_id="listExtensionModules")
async def list_modules(services: ServicesDep, admin: CurrentAdmin) -> ModulesOut:
    del admin
    found = await services.extensions.infos()
    return ModulesOut(
        safe_mode=ACTIVATION.safe_mode,
        modules=[_module(info.row, info.status) for info in found],
    )


@admin_router.post("/inspect", operation_id="inspectModulePackage")
async def inspect_upload(
    request: Request, services: ServicesDep, admin: CurrentAdmin
) -> InspectionOut:
    """Checks an uploaded package (raw body, a zip) without installing it."""
    del admin
    extensions = services.extensions
    limit = extensions.max_mb * 1024 * 1024
    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > limit:
        raise ApiError(status.HTTP_413_CONTENT_TOO_LARGE, "too_large", "Package too large")
    path = await asyncio.to_thread(extensions.new_upload)
    size = 0
    try:
        with path.open("wb") as out:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise ApiError(
                        status.HTTP_413_CONTENT_TOO_LARGE, "too_large", "Package too large"
                    )
                out.write(chunk)
        if size == 0:
            raise ApiError(status.HTTP_400_BAD_REQUEST, "empty", "Empty package")
        return _inspection(await extensions.inspect(path))
    except ExtensionError as exc:
        raise _error(exc) from exc
    finally:
        path.unlink(missing_ok=True)


@admin_router.post("/inspect-url", operation_id="inspectModuleUrl")
async def inspect_url(body: UrlIn, services: ServicesDep, admin: CurrentAdmin) -> InspectionOut:
    """Downloads a package (HTTPS only, through the address guard) and checks it."""
    del admin
    try:
        path = await services.extensions.download(body.url)
        try:
            return _inspection(await services.extensions.inspect(path))
        finally:
            path.unlink(missing_ok=True)
    except ExtensionError as exc:
        raise _error(exc) from exc


@admin_router.post("/install", operation_id="installModule")
async def install(body: InstallIn, services: ServicesDep, admin: CurrentAdmin) -> ModuleOut:
    """Installs or updates the package checked before, once its id is typed. The server and
    the worker start again with it a few seconds later."""
    try:
        row = await services.extensions.install(body.sha256, body.confirm, admin.user.id)
    except ExtensionError as exc:
        raise _error(exc) from exc
    return _module(row, services.extensions.status(row))


@admin_router.patch("/{module_id}", operation_id="configureModule")
async def configure(
    module_id: str, body: ConfigureIn, services: ServicesDep, admin: CurrentAdmin
) -> ModuleOut:
    """Enables or disables a module, or limits it to some workspaces."""
    try:
        row = await services.extensions.configure(
            module_id,
            admin.user.id,
            enabled=body.enabled,
            workspace_ids=None
            if body.workspace_ids is None
            else [str(w) for w in body.workspace_ids],
        )
    except ExtensionError as exc:
        raise _error(exc) from exc
    if body.enabled is False:
        await services.automations.suspend_for_module(module_id)
    elif body.workspace_ids is not None:
        # Those of the workspaces it may no longer be used in (#543).
        await services.automations.suspend_for_module(module_id, kept=row.workspace_ids or [])
    return _module(row, services.extensions.status(row))


@admin_router.delete("/{module_id}", operation_id="removeModule", status_code=204)
async def remove(
    module_id: str,
    body: Annotated[RemoveIn, Body()],
    services: ServicesDep,
    admin: CurrentAdmin,
) -> None:
    """Removes a module. Its blocks stay in the pages, shown as unsupported; the automations
    that use it are suspended."""
    current = await services.extensions.get(module_id)
    if current is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "not_found", "No such module")
    if body.confirm.strip() != module_id:
        raise ApiError(status.HTTP_400_BAD_REQUEST, "confirm", f"Type “{module_id}” to confirm")
    suspended = await services.automations.suspend_for_module(module_id)
    try:
        await services.extensions.remove(
            module_id, body.confirm, admin.user.id, {"automations_suspended": suspended}
        )
    except ExtensionError as exc:
        raise _error(exc) from exc


@admin_router.get("/events", operation_id="listModuleEvents")
async def events(services: ServicesDep, admin: CurrentAdmin) -> list[EventOut]:
    """The audit log of the modules, most recent first."""
    del admin
    found = await services.extensions.events()
    people = await services.identity.users_by_ids(
        list({e.actor_id for e in found if e.actor_id is not None})
    )
    out = []
    for event in found:
        person = people.get(event.actor_id) if event.actor_id else None
        out.append(
            EventOut(
                at=event.at,
                module_id=event.module_id,
                action=event.action,
                actor=None if person is None else (person.name or person.email),
                version=event.version,
                sha256=event.sha256,
                details=event.details or {},
            )
        )
    return out


@admin_router.get("/workspaces", operation_id="listModuleWorkspaces")
async def workspaces(services: ServicesDep, admin: CurrentAdmin) -> list[WorkspaceRef]:
    """The instance's workspaces, to limit a module to some of them."""
    del admin
    return [WorkspaceRef(id=w.id, name=w.name) for w in await services.workspaces.list_all()]


class ClientModuleOut(BaseModel):
    id: str
    version: str
    sha256: str
    # The client entry, served by Trameo, and its stylesheets.
    url: str
    styles: list[str]
    # Empty: every workspace.
    workspace_ids: list[UUID]


class ClientModulesOut(BaseModel):
    safe_mode: bool
    modules: list[ClientModuleOut]


@router.get("", operation_id="listClientModules")
async def client_modules(services: ServicesDep, user: OptionalUser) -> ClientModulesOut:
    """The extension modules the devices load (no sign-in needed: the sign-in screen loads
    them too). A module limited to some workspaces is listed only to their members, with
    those of its workspaces they belong to (#362)."""
    found = await services.extensions.client_modules()
    mine: set[UUID] = set()
    if user is not None:
        mine = {m.workspace_id for m in await services.access.memberships_of(user.user.id)}
    modules: list[ClientModuleOut] = []
    for m in found:
        limited = [UUID(w) for w in m.workspace_ids]
        shown = [w for w in limited if w in mine]
        if limited and not shown:
            continue
        modules.append(
            ClientModuleOut(
                id=m.id,
                version=m.version,
                sha256=m.sha256,
                url=m.url,
                styles=list(m.styles),
                workspace_ids=shown,
            )
        )
    return ClientModulesOut(safe_mode=ACTIVATION.safe_mode, modules=modules)


@router.get(
    "/files/{module_id}/{tag}/{path:path}",
    operation_id="getModuleFile",
    response_class=Response,
)
async def module_file(module_id: str, tag: str, path: str, services: ServicesDep) -> Response:
    try:
        found = await services.extensions.client_file(module_id, tag, path)
    except ExtensionError as exc:
        raise _error(exc) from exc
    return Response(
        content=found.body,
        media_type=found.media_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
