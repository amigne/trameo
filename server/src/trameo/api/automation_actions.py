"""Core automation actions on pages (#249, ADR 0044): create a page from a template,
insert blocks, set properties, check tasks, change tags, move or trash a page.

They work on copies of the documents and apply their changes through the sync hub, as
the run's acting account, so that the history shows "Automation X, triggered by Y".
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from pycrdt import Doc

from trameo.automations import Action, Context, Setting, StepError
from trameo.core.page_width import DEFAULT_PAGE_WIDTH
from trameo.documents.automation_ops import (
    OperationError,
    change_tags,
    check_tasks,
    content_json,
    create_page,
    insert_blocks,
    move_page,
    render_template,
    set_values,
    template_chain,
    trash_page,
    write_content,
)
from trameo.documents.properties import root_entry
from trameo.documents.rows import RowError, update_row
from trameo.documents.tree import read_tree
from trameo.transfer.markdown_in import FileTarget, Options, PageTarget, convert
from trameo.workspaces.service import root_doc_id

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

CREATE_PAGE = "core.create_page"
INSERT_BLOCKS = "core.insert_blocks"
SET_PROPERTIES = "core.set_properties"
CHECK_TASKS = "core.check_tasks"
CHANGE_TAGS = "core.change_tags"
MOVE_PAGE = "core.move_page"
POSITIONS = ("end", "start", "heading")


class _NoLinks:
    def page(self, target: str) -> PageTarget | None:
        return None

    def page_by_id(self, page_id: str) -> PageTarget | None:
        return None

    def file(self, target: str) -> FileTarget | None:
        return None


def _uuid(value: object, what: str) -> UUID:
    try:
        return UUID(str(value))
    except ValueError as exc:
        raise StepError(f"The {what} is not valid.") from exc


def _names(value: object) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    return [part.strip() for part in str(value).split(",") if part.strip()]


async def _copy(services: Services, doc_id: str) -> Doc[Any]:
    source = await services.load_doc(doc_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    return doc


async def owned_item(services: Services, workspace_id: UUID, item: UUID) -> bool:
    """Whether the workspace owns an item named by its root document (#480)."""
    owners = await services.documents.claim_pages([item], workspace_id)
    return owners.get(item) == workspace_id


async def template_blocks(
    services: Services, workspace_id: UUID, template_id: UUID, variables: dict[str, str]
) -> list[dict[str, Any]]:
    """The content of a template, its parents' in place of `{{PARENT}}`, variables filled.
    Raises `OperationError` for a template that does not exist."""
    root = await _copy(services, root_doc_id(workspace_id))
    chain = template_chain(root, template_id)
    # The parents are named by the root document: never another workspace's (#480).
    owners = await services.documents.claim_pages(chain, workspace_id)
    foreign = [i for i, page in enumerate(chain) if owners.get(page) != workspace_id]
    if foreign:
        chain = chain[foreign[-1] + 1 :]
    if not chain or chain[-1] != template_id:
        raise OperationError("The template does not exist.")
    contents = {page: content_json(await _copy(services, str(page))) for page in chain}

    def parent_of(page: UUID) -> UUID | None:
        entry = root_entry(root, page)
        raw = entry.get("templateParent") if entry is not None else None
        try:
            found = UUID(raw) if isinstance(raw, str) else None
        except ValueError:
            return None
        return found if found in contents else None

    return render_template(template_id, contents.get, parent_of, variables)


class PageActions:
    def __init__(self, services: Services) -> None:
        self.services = services

    # Helpers

    async def _copy(self, doc_id: str) -> Doc[Any]:
        """A copy of a document: the change is computed on it, then applied by the hub."""
        source = await self.services.load_doc(doc_id)
        doc: Doc[Any] = Doc()
        doc.apply_update(source.get_update())
        return doc

    def _page(self, context: Context, config: dict[str, Any]) -> UUID:
        raw = config.get("page") or context.variables.get("trigger", {}).get("page_id")
        if not raw:
            raise StepError("No page: choose one, or use a trigger about a page.")
        return _uuid(raw, "page")

    async def _variables(self, context: Context, title: str) -> dict[str, str]:
        zone = ZoneInfo(self.services.settings.time_zone)
        now = context.now.astimezone(zone)
        users = await self.services.identity.users_by_ids([context.acting_id])
        acting = users.get(context.acting_id)
        return {
            "date": now.date().isoformat(),
            "time": now.strftime("%H:%M"),
            "title": title,
            "author": acting.name if acting is not None else "",
        }

    async def _members(self, context: Context) -> list[str]:
        return [
            str(m) for m in await self.services.automations.rights.members(context.workspace_id)
        ]

    async def _template_blocks(
        self, context: Context, template_id: UUID, title: str
    ) -> list[dict[str, Any]]:
        try:
            return await template_blocks(
                self.services,
                context.workspace_id,
                template_id,
                await self._variables(context, title),
            )
        except OperationError as exc:
            raise StepError(str(exc)) from exc

    # Actions

    async def create(self, context: Context, config: dict[str, Any]) -> dict[str, Any]:
        folder = _uuid(config["folder"], "folder") if config.get("folder") else None
        template = _uuid(config["template"], "template") if config.get("template") else None
        if folder is not None:
            await context.require_page(folder, "write")
        else:
            await context.require_workspace("write")
        if template is not None:
            await context.require_page(template, "read")
        root_id = root_doc_id(context.workspace_id)
        root = await self._copy(root_id)
        title = str(config.get("title") or "")[:500]
        workspace = await self.services.workspaces.get(context.workspace_id)
        try:
            page_id, title, update = create_page(
                root,
                title=title,
                parent=folder,
                template_id=template,
                created_by=context.acting_id,
                variables=await self._variables(context, title),
                width=workspace.default_page_width if workspace else DEFAULT_PAGE_WIDTH,
            )
        except OperationError as exc:
            raise StepError(str(exc)) from exc
        blocks = (
            await self._template_blocks(context, template, title) if template is not None else []
        )
        await context.write(root_id, update)
        # The next steps find the new page (rights, workspace) once it is projected.
        await self.services.projector.flush()
        if blocks:
            content = write_content(Doc(), blocks)
            if content is not None:
                await context.write(str(page_id), content)
        return {"page_id": str(page_id), "title": title}

    async def insert(self, context: Context, config: dict[str, Any]) -> dict[str, Any]:
        page_id = self._page(context, config)
        await context.require_page(page_id, "write")
        position = str(config.get("position") or "end")
        heading = str(config.get("heading") or "")
        if position == "heading" and not heading:
            raise StepError("Name the heading to insert under.")
        if config.get("template"):
            template = _uuid(config["template"], "template")
            await context.require_page(template, "read")
            page = await self.services.documents.get_page(page_id)
            blocks = await self._template_blocks(
                context, template, page.title if page is not None else ""
            )
        else:
            markdown = str(config.get("markdown") or "")
            if not markdown.strip():
                raise StepError("Nothing to insert: give a text or a template.")
            outcome = await asyncio.to_thread(
                convert, markdown, _NoLinks(), Options(origin="automation")
            )
            blocks = list(outcome.doc.get("content", []))
        doc = await self._copy(str(page_id))
        try:
            update = insert_blocks(doc, blocks, position, heading)
        except OperationError as exc:
            raise StepError(str(exc)) from exc
        if update is not None:
            await context.write(str(page_id), update)
        return {"page_id": str(page_id), "inserted": len(blocks)}

    async def set_properties(self, context: Context, config: dict[str, Any]) -> dict[str, Any]:
        page_id = self._page(context, config)
        await context.require_page(page_id, "write")
        values = config.get("values")
        if not isinstance(values, dict) or not values:
            raise StepError("No values to set.")
        root_id = root_doc_id(context.workspace_id)
        root = await self._copy(root_id)
        nodes = {n.id: n for n in read_tree(root)}
        node = nodes.get(page_id)
        parent = nodes.get(node.parent_id) if node is not None and node.parent_id else None
        if parent is not None and not await owned_item(
            self.services, context.workspace_id, parent.id
        ):
            # A parent named by the root document but owned elsewhere (#480).
            parent = None
        members = await self._members(context)
        try:
            if parent is not None and parent.kind == "database":
                db = await self._copy(str(parent.id))
                updates = update_row(root, db, page_id, None, values, context.acting_id, members)
                if updates.db is not None:
                    await context.write(str(parent.id), updates.db)
                if updates.root is not None:
                    await context.write(root_id, updates.root, page_id)
            else:
                update = set_values(root, page_id, values, members, context.acting_id)
                if update is not None:
                    await context.write(root_id, update, page_id)
        except (RowError, OperationError) as exc:
            raise StepError(str(exc)) from exc
        return {"page_id": str(page_id)}

    async def check(self, context: Context, config: dict[str, Any]) -> dict[str, Any]:
        page_id = self._page(context, config)
        await context.require_page(page_id, "write")
        checked = config.get("checked")
        doc = await self._copy(str(page_id))
        try:
            changed, update = check_tasks(
                doc, checked is not False, str(config.get("heading") or "")
            )
        except OperationError as exc:
            raise StepError(str(exc)) from exc
        if update is not None:
            await context.write(str(page_id), update)
        return {"page_id": str(page_id), "changed": changed}

    async def tags(self, context: Context, config: dict[str, Any]) -> dict[str, Any]:
        page_id = self._page(context, config)
        await context.require_page(page_id, "write")
        add, remove = _names(config.get("add")), _names(config.get("remove"))
        if not add and not remove:
            raise StepError("No tag to add or remove.")
        root_id = root_doc_id(context.workspace_id)
        root = await self._copy(root_id)
        try:
            update = change_tags(root, page_id, add, remove, context.acting_id)
        except OperationError as exc:
            raise StepError(str(exc)) from exc
        if update is not None:
            await context.write(root_id, update, page_id)
        return {"page_id": str(page_id)}

    async def move(self, context: Context, config: dict[str, Any]) -> dict[str, Any]:
        page_id = self._page(context, config)
        await context.require_page(page_id, "write")
        root_id = root_doc_id(context.workspace_id)
        root = await self._copy(root_id)
        try:
            if config.get("trash") is True:
                update = trash_page(root, page_id)
            else:
                folder = _uuid(config["folder"], "folder") if config.get("folder") else None
                if folder is not None:
                    await context.require_page(folder, "write")
                update = move_page(root, page_id, folder)
        except OperationError as exc:
            raise StepError(str(exc)) from exc
        if update is not None:
            await context.write(root_id, update, page_id)
        return {"page_id": str(page_id)}


def page_actions(services: Services) -> list[Action]:
    """The core actions on pages; `where="both"`: devices run them offline too (#246)."""
    actions = PageActions(services)
    page = Setting("page", "page", "Page")
    return [
        Action(
            CREATE_PAGE,
            "Create a page",
            "Creates a page, from a template if one is chosen, in a folder or at the root.",
            settings=(
                Setting("title", "text", "Title"),
                Setting("folder", "page", "Folder"),
                Setting("template", "page", "Template"),
            ),
            outputs=("page_id", "title"),
            where="both",
            run=actions.create,
        ),
        Action(
            INSERT_BLOCKS,
            "Insert content",
            "Inserts text (Markdown) or a template into a page.",
            settings=(
                page,
                Setting("position", "choice", "Where", choices=POSITIONS),
                Setting("heading", "text", "Under the heading"),
                Setting("markdown", "text", "Text"),
                Setting("template", "page", "Template"),
            ),
            outputs=("page_id", "inserted"),
            # Changes a page's content: done by the server (#246).
            where="server",
            run=actions.insert,
        ),
        Action(
            SET_PROPERTIES,
            "Set properties",
            "Sets property values of a page or a database row.",
            settings=(page, Setting("values", "any", "Values", required=True)),
            outputs=("page_id",),
            # Changes an existing page: done by the server, so the change is the
            # automation's in the history, not the person's who clicked (#719).
            where="server",
            run=actions.set_properties,
        ),
        Action(
            CHECK_TASKS,
            "Check tasks",
            "Checks or unchecks the tasks of a page, or those under a heading.",
            settings=(
                page,
                Setting("checked", "boolean", "Checked"),
                Setting("heading", "text", "Under the heading"),
            ),
            outputs=("page_id", "changed"),
            # Changes a page's content: done by the server (#246).
            where="server",
            run=actions.check,
        ),
        Action(
            CHANGE_TAGS,
            "Add or remove tags",
            "Adds tags to a page (created if needed) or removes some.",
            settings=(page, Setting("add", "any", "Add"), Setting("remove", "any", "Remove")),
            outputs=("page_id",),
            # Changes an existing page: done by the server, so the change is the
            # automation's in the history, not the person's who clicked (#719).
            where="server",
            run=actions.tags,
        ),
        Action(
            MOVE_PAGE,
            "Move a page",
            "Moves a page to a folder or to the root, or puts it in the trash.",
            settings=(
                page,
                Setting("folder", "page", "Folder"),
                Setting("trash", "boolean", "To the trash"),
            ),
            outputs=("page_id",),
            # Changes an existing page: done by the server, so the change is the
            # automation's in the history, not the person's who clicked (#719).
            where="server",
            run=actions.move,
        ),
    ]
