"""Writing pages through the API (#213): create a page from Markdown, write a page's
content, set its properties. Each write is a change to the page's documents, made for the
account (its token's owner), as in the editor: it shows in the page history."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, status
from pycrdt import Doc
from pydantic import BaseModel, Field

from trameo.api.automation_actions import owned_item, template_blocks
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.pages import readable_page
from trameo.api.v1.workspaces import require
from trameo.documents.automation_ops import (
    OperationError,
    create_page,
    insert_blocks,
    replace_content,
    set_values,
    write_content,
)
from trameo.documents.models import Page
from trameo.documents.rows import RowError, update_row
from trameo.documents.tree import read_tree
from trameo.transfer.markdown_in import FileTarget, Options, PageTarget, convert
from trameo.workspaces.service import root_doc_id

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

router = APIRouter(tags=["pages"])

MAX_MARKDOWN = 1_000_000


class _Titles:
    """`[[Title]]` links, to the pages of the workspace with that title."""

    def __init__(self, pages: list[Page]) -> None:
        self._by_title: dict[str, Page] = {}
        for page in pages:
            if page.trashed_at is None and page.title.strip():
                self._by_title.setdefault(page.title.strip().casefold(), page)

    def page(self, target: str) -> PageTarget | None:
        found = self._by_title.get(target.strip().casefold())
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


class ContentIn(BaseModel):
    markdown: str = Field(min_length=1, max_length=MAX_MARKDOWN)
    mode: Literal["append", "replace"] = Field(
        default="append", description="Added at the end, or in place of the content."
    )


class PropertiesIn(BaseModel):
    values: dict[str, Any] = Field(
        min_length=1, description="Values by property name or id; null empties a value."
    )


class PageWrittenOut(BaseModel):
    id: UUID


async def _copy(services: Services, doc_id: str) -> Doc[Any]:
    source = await services.load_doc(doc_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    return doc


def _refused(exc: Exception) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "page_write_refused", str(exc))


async def _blocks(services: Services, workspace_id: UUID, markdown: str) -> list[dict[str, Any]]:
    pages = await services.documents.list_pages(workspace_id)
    outcome = convert(markdown, _Titles(pages), Options(origin="api"))
    return [dict(block) for block in outcome.doc.get("content", [])]


async def _variables(services: Services, user: CurrentUser, title: str) -> dict[str, str]:
    now = datetime.now(UTC).astimezone(ZoneInfo(services.settings.time_zone))
    return {
        "date": now.date().isoformat(),
        "time": now.strftime("%H:%M"),
        "title": title,
        "author": user.user.name,
    }


async def _set_properties(
    services: Services, user: CurrentUser, workspace_id: UUID, page_id: UUID, values: dict[str, Any]
) -> None:
    root_id = root_doc_id(workspace_id)
    root = await _copy(services, root_id)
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
            updates = update_row(root, db, page_id, None, values, user.user.id, members)
            if updates.db is not None:
                await services.hub.apply_server_update(str(parent.id), updates.db, user)
            if updates.root is not None:
                await services.hub.apply_server_update(root_id, updates.root, user)
        else:
            update = set_values(root, page_id, values, members, user.user.id)
            if update is not None:
                await services.hub.apply_server_update(root_id, update, user)
    except (RowError, OperationError) as exc:
        raise _refused(exc) from exc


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
    workspace_id: UUID, body: PageCreateIn, services: ServicesDep, user: CurrentUser
) -> PageCreatedOut:
    """Creates a page, from a template if one is given, with Markdown content and property
    values. `[[Title]]` links point to the pages of the workspace with that title."""
    await require(services, user, workspace_id, "write")
    for other in (body.parent_id, body.template_id):
        if other is not None:
            page = await services.documents.get_page(other)
            if page is None or page.workspace_id != workspace_id:
                raise _refused(OperationError("The parent or template is not in the workspace."))
    root_id = root_doc_id(workspace_id)
    root = await _copy(services, root_id)
    try:
        page_id, title, update = create_page(
            root,
            title=body.title,
            parent=body.parent_id,
            template_id=body.template_id,
            created_by=user.user.id,
            variables=await _variables(services, user, body.title),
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
    if body.markdown:
        blocks += await _blocks(services, workspace_id, body.markdown)
    await services.hub.apply_server_update(root_id, update, user)
    await services.projector.flush()
    if blocks:
        content = write_content(Doc(), blocks)
        if content is not None:
            await services.hub.apply_server_update(str(page_id), content, user)
    if body.properties:
        await _set_properties(services, user, workspace_id, page_id, body.properties)
    return PageCreatedOut(id=page_id, title=title)


@router.post(
    "/pages/{page_id}/content",
    operation_id="writePageContent",
    responses={
        403: {"description": "the role or the token does not allow writing"},
        404: {"description": "unknown page, or an item without content (folder)"},
    },
)
async def write(
    page_id: UUID, body: ContentIn, services: ServicesDep, user: CurrentUser
) -> PageWrittenOut:
    """Adds Markdown at the end of a page, or replaces its content with it."""
    page, _ = await readable_page(services, user, page_id)
    await require(services, user, page.workspace_id, "write")
    if page.kind != "page":
        raise ApiError(404, "not_a_page", "This item is not a page")
    blocks = await _blocks(services, page.workspace_id, body.markdown)
    doc = await _copy(services, str(page_id))
    try:
        update = (
            replace_content(doc, blocks)
            if body.mode == "replace"
            else insert_blocks(doc, blocks, "end", "")
        )
    except OperationError as exc:
        raise _refused(exc) from exc
    if update is not None:
        await services.hub.apply_server_update(str(page_id), update, user)
    return PageWrittenOut(id=page_id)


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
    page, _ = await readable_page(services, user, page_id)
    await require(services, user, page.workspace_id, "write")
    await _set_properties(services, user, page.workspace_id, page_id, body.values)
    return PageWrittenOut(id=page_id)
