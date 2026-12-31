"""Writing pages through the API (#213): create a page from Markdown, write a page's
content (whole, or a section under a heading, #499), set its properties, move it, change
its tags (#499). Each write is a change to the page's documents, made for the
account (its token's owner), as in the editor: it shows in the page history."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request, status
from pycrdt import Doc
from pydantic import BaseModel, Field

from trameo.api.automation_actions import owned_item, template_blocks
from trameo.api.errors import ApiError
from trameo.api.link_rewrite import instance_origin
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.pages import page_access
from trameo.api.v1.workspaces import require
from trameo.core.token_scope import for_model
from trameo.documents.automation_ops import (
    OperationError,
    change_tags,
    create_page,
    insert_blocks,
    move_page,
    replace_content,
    replace_section,
    set_values,
    template_chain,
    write_content,
)
from trameo.documents.models import Page
from trameo.documents.rows import RowError, update_row
from trameo.documents.tree import read_tree
from trameo.identity import SessionUser
from trameo.transfer.markdown_in import FileTarget, Options, PageTarget, convert
from trameo.workspaces.service import root_doc_id

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

router = APIRouter(tags=["pages"])

MAX_MARKDOWN = 1_000_000


class _Titles:
    """`[[Title]]` links to the pages of the workspace with that title, and `/p/<id>` links
    to a page by id (#782). The pages are already limited to those the writer may read, so a
    page the AI may not read is not found here and its title is never revealed (#715)."""

    def __init__(self, pages: list[Page]) -> None:
        self._by_title: dict[str, Page] = {}
        self._by_id: dict[str, Page] = {}
        for page in pages:
            if not page.in_trash and page.title.strip():
                self._by_title.setdefault(page.title.strip().casefold(), page)
            if not page.in_trash:
                self._by_id[str(page.id)] = page

    def page(self, target: str) -> PageTarget | None:
        found = self._by_title.get(target.strip().casefold())
        return PageTarget(found.id, found.title.strip()) if found else None

    def page_by_id(self, page_id: str) -> PageTarget | None:
        found = self._by_id.get(page_id)
        return PageTarget(found.id, found.title.strip()) if found else None

    def file(self, target: str) -> FileTarget | None:
        return None


class PageCreateIn(BaseModel):
    title: str = Field(default="", max_length=500)
    parent_id: UUID | None = Field(default=None, description="A folder or page; none: the root.")
    template_id: UUID | None = Field(
        default=None, description="A template of the workspace: its content and properties."
    )
    markdown: str | None = Field(
        default=None,
        max_length=MAX_MARKDOWN,
        description="Content, in Markdown; after the template's content, if any.",
    )
    properties: dict[str, Any] | None = Field(
        default=None, description="Property values, by property name or id."
    )


class PageCreatedOut(BaseModel):
    id: UUID
    title: str
    warnings: list[str] = Field(
        default_factory=list,
        description="Links that could not be made, and other notices about the content.",
    )


class ContentIn(BaseModel):
    markdown: str = Field(min_length=1, max_length=MAX_MARKDOWN)
    mode: Literal["append", "replace"] = Field(
        default="append", description="Added at the end, or in place of the content."
    )
    heading: str | None = Field(
        default=None,
        max_length=500,
        description=(
            "The text of a heading (case ignored): `append` adds at the end of its section, "
            "`replace` replaces the section's content and keeps the heading. The section "
            "ends at the next heading of the same level or above."
        ),
    )


class MoveIn(BaseModel):
    parent_id: UUID | None = Field(
        description="A folder or page of the same workspace; null: the root."
    )


class TagsIn(BaseModel):
    add: list[str] = Field(
        default_factory=list, max_length=50, description="Tag names; a new name creates the tag."
    )
    remove: list[str] = Field(default_factory=list, max_length=50, description="Tag names.")


class PropertiesIn(BaseModel):
    values: dict[str, Any] = Field(
        min_length=1, description="Values by property name or id; null empties a value."
    )


class PageWrittenOut(BaseModel):
    id: UUID
    warnings: list[str] = Field(
        default_factory=list,
        description="Links that could not be made, and other notices about the content.",
    )


async def _copy(services: Services, doc_id: str) -> Doc[Any]:
    source = await services.load_doc(doc_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    return doc


def _refused(exc: Exception) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "page_write_refused", str(exc))


def _instance_bases(services: Services, request: Request) -> tuple[str, ...]:
    """Origins at which this instance is reached, so that a link to `<origin>/p/<id>`
    becomes a page link (#782): the configured public address, and the one of this request."""
    bases = {
        origin
        for origin in (
            instance_origin(services.settings.public_url),
            instance_origin(str(request.base_url)),
        )
        if origin is not None
    }
    return tuple(bases)


async def _blocks(
    services: Services, workspace_id: UUID, markdown: str, bases: tuple[str, ...]
) -> tuple[list[dict[str, Any]], list[str]]:
    pages = await services.documents.list_pages(workspace_id)
    if for_model():
        # A model links only to the pages it may read (#715).
        pages = [p for p in pages if p.ai_access == "all"]
    options = Options(origin="api", page_url_bases=bases)
    outcome = await asyncio.to_thread(convert, markdown, _Titles(pages), options)
    blocks = [dict(block) for block in outcome.doc.get("content", [])]
    return blocks, outcome.warnings


async def _variables(services: Services, user: SessionUser, title: str) -> dict[str, str]:
    now = datetime.now(UTC).astimezone(ZoneInfo(services.settings.time_zone))
    return {
        "date": now.date().isoformat(),
        "time": now.strftime("%H:%M"),
        "title": title,
        "author": user.user.name,
    }


async def _property_updates(
    services: Services,
    root: Doc[Any],
    user: SessionUser,
    workspace_id: UUID,
    page_id: UUID,
    values: dict[str, Any],
) -> list[tuple[str, bytes]]:
    """The updates that set the properties of a page, each with its document; `root` holds
    the page. Nothing is written when a property is unknown or does not fit."""
    root_id = root_doc_id(workspace_id)
    nodes = {n.id: n for n in read_tree(root)}
    node = nodes.get(page_id)
    parent = nodes.get(node.parent_id) if node is not None and node.parent_id else None
    if parent is not None and not await owned_item(services, workspace_id, parent.id):
        # A parent named by the root document but owned elsewhere (#480).
        parent = None
    members = [str(m) for m in await services.automations.rights.members(workspace_id)]
    try:
        if parent is not None and parent.kind == "database":
            db = await _copy(services, str(parent.id))
            row = update_row(root, db, page_id, None, values, user.user.id, members)
            found = [(str(parent.id), row.db), (root_id, row.root)]
        else:
            found = [(root_id, set_values(root, page_id, values, members, user.user.id))]
    except (RowError, OperationError) as exc:
        raise _refused(exc) from exc
    return [(doc_id, update) for doc_id, update in found if update is not None]


async def _write_properties(
    services: Services,
    user: SessionUser,
    workspace_id: UUID,
    page_id: UUID,
    updates: list[tuple[str, bytes]],
) -> None:
    root_id = root_doc_id(workspace_id)
    for doc_id, update in updates:
        item = page_id if doc_id == root_id else None
        await services.hub.apply_server_update(doc_id, update, user, item=item)


@router.post(
    "/workspaces/{workspace_id}/pages",
    operation_id="createPage",
    status_code=status.HTTP_201_CREATED,
    responses={
        403: {"description": "the role or the token does not allow writing"},
        404: {"description": "unknown workspace"},
        422: {"description": "unknown parent or template, or a property value that does not fit"},
    },
)
async def create(
    workspace_id: UUID,
    body: PageCreateIn,
    services: ServicesDep,
    user: CurrentUser,
    request: Request,
) -> PageCreatedOut:
    """Creates a page, from a template if one is given, with Markdown content and property
    values. `[[Title]]` links point to the pages of the workspace with that title, and
    `[label](/p/<id>)` to the page with that id."""
    workspace, _ = await require(services, user, workspace_id, "write")
    for other in (body.parent_id, body.template_id):
        if other is not None:
            page = await services.documents.get_page(other)
            if page is None or page.workspace_id != workspace_id:
                raise _refused(OperationError("The parent or template is not in the workspace."))
    root_id = root_doc_id(workspace_id)
    root = await _copy(services, root_id)
    if for_model() and body.template_id is not None:
        # The template and those it inherits from (#432): a model reads them all (#712).
        chain = template_chain(root, body.template_id)
        known = await services.documents.get_pages(chain)
        if any(i not in known or known[i].ai_access != "all" for i in chain):
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "ai_access_restricted",
                "AI may not read a template this one inherits from",
            )
    try:
        page_id, title, update = create_page(
            root,
            title=body.title,
            parent=body.parent_id,
            template_id=body.template_id,
            created_by=user.user.id,
            variables=await _variables(services, user, body.title),
            width=workspace.default_page_width,
        )
        blocks = (
            await template_blocks(
                services,
                workspace_id,
                body.template_id,
                await _variables(services, user, title),
            )
            if body.template_id is not None
            else []
        )
    except OperationError as exc:
        raise _refused(exc) from exc
    warnings: list[str] = []
    if body.markdown:
        more, warnings = await _blocks(
            services, workspace_id, body.markdown, _instance_bases(services, request)
        )
        blocks += more
    # Before anything is written: a refused property leaves no page behind (#1155).
    properties = (
        await _property_updates(services, root, user, workspace_id, page_id, body.properties)
        if body.properties
        else []
    )
    await services.hub.apply_server_update(root_id, update, user)
    await services.projector.flush()
    if blocks:
        content = write_content(Doc(), blocks)
        if content is not None:
            await services.hub.apply_server_update(str(page_id), content, user)
    await _write_properties(services, user, workspace_id, page_id, properties)
    return PageCreatedOut(id=page_id, title=title, warnings=warnings)


@router.post(
    "/pages/{page_id}/content",
    operation_id="writePageContent",
    responses={
        403: {"description": "the role or the token does not allow writing"},
        404: {"description": "unknown page, or an item without content (folder)"},
        422: {"description": "the heading is not in the page"},
    },
)
async def write(
    page_id: UUID, body: ContentIn, services: ServicesDep, user: CurrentUser, request: Request
) -> PageWrittenOut:
    """Adds Markdown at the end of a page, or replaces its content with it; with a
    `heading`, the same within the section under that heading."""
    page, _ = await page_access(services, user, page_id, "write")
    if page.kind != "page":
        raise ApiError(404, "not_a_page", "This item is not a page")
    blocks, warnings = await _blocks(
        services, page.workspace_id, body.markdown, _instance_bases(services, request)
    )
    doc = await _copy(services, str(page_id))
    heading = (body.heading or "").strip()
    try:
        if heading:
            update = (
                replace_section(doc, heading, blocks)
                if body.mode == "replace"
                else insert_blocks(doc, blocks, "heading", heading)
            )
        else:
            update = (
                replace_content(doc, blocks)
                if body.mode == "replace"
                else insert_blocks(doc, blocks, "end", "")
            )
    except OperationError as exc:
        raise _refused(exc) from exc
    if update is not None:
        await services.hub.apply_server_update(str(page_id), update, user)
    return PageWrittenOut(id=page_id, warnings=warnings)


@router.patch(
    "/pages/{page_id}/properties",
    operation_id="setPageProperties",
    responses={
        403: {"description": "the role or the token does not allow writing"},
        404: {"description": "unknown page"},
        422: {"description": "unknown property, or a value that does not fit"},
    },
)
async def set_properties(
    page_id: UUID, body: PropertiesIn, services: ServicesDep, user: CurrentUser
) -> PageWrittenOut:
    """Sets property values of a page or a database row, by property name or id."""
    page, _ = await page_access(services, user, page_id, "write")
    root = await _copy(services, root_doc_id(page.workspace_id))
    updates = await _property_updates(services, root, user, page.workspace_id, page_id, body.values)
    await _write_properties(services, user, page.workspace_id, page_id, updates)
    return PageWrittenOut(id=page_id)


@router.post(
    "/pages/{page_id}/move",
    operation_id="movePage",
    responses={
        403: {"description": "the role or the token does not allow writing"},
        404: {"description": "unknown page"},
        422: {"description": "unknown parent, or a parent under the page itself"},
    },
)
async def move(
    page_id: UUID, body: MoveIn, services: ServicesDep, user: CurrentUser
) -> PageWrittenOut:
    """Files a page (or folder, database) last under a folder or page, or at the root."""
    page, _ = await page_access(services, user, page_id, "write")
    if body.parent_id is not None:
        parent = await services.documents.get_page(body.parent_id)
        if parent is None or parent.workspace_id != page.workspace_id or parent.in_trash:
            raise _refused(OperationError("The parent is not in the workspace."))
        if parent.kind == "database":
            raise _refused(OperationError("A database holds rows, not pages."))
    root_id = root_doc_id(page.workspace_id)
    root = await _copy(services, root_id)
    try:
        update = move_page(root, page_id, body.parent_id)
    except OperationError as exc:
        raise _refused(exc) from exc
    if update is not None:
        await services.hub.apply_server_update(root_id, update, user, item=page_id)
        await services.projector.flush()
    return PageWrittenOut(id=page_id)


@router.post(
    "/pages/{page_id}/tags",
    operation_id="changePageTags",
    responses={
        403: {"description": "the role or the token does not allow writing"},
        404: {"description": "unknown page"},
    },
)
async def tags(
    page_id: UUID, body: TagsIn, services: ServicesDep, user: CurrentUser
) -> PageWrittenOut:
    """Adds tags to a page by name (a new name creates the tag) and removes others."""
    page, _ = await page_access(services, user, page_id, "write")
    root_id = root_doc_id(page.workspace_id)
    root = await _copy(services, root_id)
    try:
        update = change_tags(root, page_id, body.add, body.remove, user.user.id)
    except OperationError as exc:
        raise _refused(exc) from exc
    if update is not None:
        await services.hub.apply_server_update(root_id, update, user, item=page_id)
        await services.projector.flush()
    return PageWrittenOut(id=page_id)
