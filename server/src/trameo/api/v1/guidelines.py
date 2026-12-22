"""What an AI needs to file content as a workspace expects (#499): the workspace's AI
guidelines page, chosen by its owners, and the list of its templates."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, status
from pycrdt import Map
from pydantic import BaseModel, Field

from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.documents.tree import PAGES, read_tree
from trameo.workspaces.service import root_doc_id

router = APIRouter(tags=["workspaces"])


class GuidelinesOut(BaseModel):
    page_id: UUID | None = Field(
        description="The page holding the guidelines; null: the workspace has none. Read it "
        "with `exportPageMarkdown`."
    )
    title: str | None


class GuidelinesIn(BaseModel):
    page_id: UUID | None = Field(description="A page of the workspace; null: none.")


class TemplateOut(BaseModel):
    id: UUID
    title: str
    kind: Literal["page", "row"] = Field(
        description="A page template, or a row template of a database (`database_id`)."
    )
    database_id: UUID | None
    default_for: list[UUID] = Field(
        description="The folders, pages or database whose new items start from it."
    )
    parent_template_id: UUID | None = Field(description="The template it inherits from.")


async def _guidelines(services: Any, workspace_id: UUID) -> GuidelinesOut:
    page_id = (await services.ai.guidelines_pages([workspace_id])).get(workspace_id)
    page = await services.documents.get_page(page_id) if page_id is not None else None
    if page is None or page.in_trash or page.workspace_id != workspace_id:
        return GuidelinesOut(page_id=None, title=None)
    return GuidelinesOut(page_id=page.id, title=page.title)


@router.get(
    "/workspaces/{workspace_id}/ai-guidelines",
    operation_id="getAiGuidelines",
    responses={404: {"description": "unknown workspace"}},
)
async def get_guidelines(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> GuidelinesOut:
    """The page that tells AI how the workspace is organised: where things go, the format
    of pages, the templates and properties to use. A page in the trash counts as none."""
    await require(services, user, workspace_id, "read")
    return await _guidelines(services, workspace_id)


@router.put(
    "/workspaces/{workspace_id}/ai-guidelines",
    operation_id="setAiGuidelines",
    responses={
        403: {"description": "only the workspace's owners choose it"},
        422: {"description": "not a page of the workspace"},
    },
)
async def set_guidelines(
    workspace_id: UUID, body: GuidelinesIn, services: ServicesDep, user: CurrentUser
) -> GuidelinesOut:
    """Chooses (or clears) the AI guidelines page of a workspace (owners)."""
    await require(services, user, workspace_id, "manage")
    if body.page_id is not None:
        page = await services.documents.get_page(body.page_id)
        if (
            page is None
            or page.workspace_id != workspace_id
            or page.kind != "page"
            or page.in_trash
        ):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "guidelines_not_a_page",
                "Choose a page of this workspace",
            )
    await services.ai.set_guidelines_page(workspace_id, body.page_id, user.user.id)
    return await _guidelines(services, workspace_id)


@router.get(
    "/workspaces/{workspace_id}/templates",
    operation_id="listTemplates",
    responses={404: {"description": "unknown workspace"}},
)
async def list_templates(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> list[TemplateOut]:
    """The page templates and the row templates of a workspace, trash excluded: pass their
    id to `createPage` (`template_id`)."""
    await require(services, user, workspace_id, "read")
    root = (await services.store.load(root_doc_id(workspace_id))).doc
    nodes = {n.id: n for n in read_tree(root)}
    entries = root.get(PAGES, type=Map)
    defaults: dict[UUID, list[UUID]] = {}
    inherits: dict[UUID, UUID] = {}
    for node in nodes.values():
        if node.trashed_at_ms is not None:
            continue
        entry = entries.get(str(node.id))
        if not isinstance(entry, Map):
            continue
        for key, into in (("defaultTemplate", defaults), ("templateParent", None)):
            raw = entry.get(key)
            try:
                target = UUID(raw) if isinstance(raw, str) else None
            except ValueError:
                target = None
            if target is None:
                continue
            if into is None:
                inherits[node.id] = target
            else:
                into.setdefault(target, []).append(node.id)

    def trashed(node_id: UUID | None) -> bool:
        seen: set[UUID] = set()
        while node_id is not None and node_id in nodes and node_id not in seen:
            seen.add(node_id)
            if nodes[node_id].trashed_at_ms is not None:
                return True
            node_id = nodes[node_id].parent_id
        return False

    out: list[TemplateOut] = []
    for node in sorted(nodes.values(), key=lambda n: (n.title.casefold(), str(n.id))):
        if not node.template or trashed(node.id):
            continue
        parent = nodes.get(node.parent_id) if node.parent_id else None
        in_database = parent is not None and parent.kind == "database"
        parent_template = inherits.get(node.id)
        out.append(
            TemplateOut(
                id=node.id,
                title=node.title,
                kind="row" if in_database else "page",
                database_id=parent.id if in_database and parent is not None else None,
                default_for=sorted(
                    (d for d in defaults.get(node.id, []) if not trashed(d)), key=str
                ),
                parent_template_id=parent_template if parent_template in nodes else None,
            )
        )
    return out
