"""Reading rules shared by the API and the worker (which may not import the API)."""

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pycrdt import Doc

from trameo.access import AccessService, allows
from trameo.blocks import LoadSynced, Node, expand_synced
from trameo.core.i18n import tr
from trameo.documents import SYNCED_KIND, DocumentService
from trameo.documents.automation_ops import TEMPLATE_PARENT, expand_template, template_chain
from trameo.documents.linked import load_linked
from trameo.documents.page_lists import expand_page_lists, has_page_list
from trameo.documents.properties import (
    LinkedColumns,
    ValueReader,
    database_columns,
    former_member,
    page_titles,
    page_values,
    root_entry,
)
from trameo.documents.row_template import (
    CONTENT_TEMPLATE,
    Column,
    RenderedRowTemplate,
    ValueNames,
    expand_template_content,
    render_row_template,
    row_variables,
)
from trameo.documents.search_text import page_content
from trameo.documents.tree import (
    PageNode,
    ai_levels,
    effective_parents,
    read_synced,
    read_tree,
    tree_of,
)
from trameo.files import AttachmentInfo, FileService
from trameo.identity import IdentityService, UserInfo
from trameo.workspaces import root_doc_id

LoadDoc = Callable[[str], Awaitable[Doc[Any]]]
# Account id → name of the members of the workspace.
People = Callable[[], Awaitable[Mapping[str, str]]]
# Content of a page with what it shows from elsewhere (ADR 0028, #347).
ExpandPage = Callable[[Node, UUID], Awaitable[Node]]


async def owned_ids(documents: DocumentService, workspace_id: UUID, root: Doc[Any]) -> set[UUID]:
    """The items of a workspace's tree (pages, folders, databases, synced contents) that the
    workspace owns. Its root document is written by its members: an entry may be keyed by
    another workspace's id, whose documents must never be read through it (#453, #454).
    Ids nobody owns yet are reserved for the workspace, as the tree projection does."""
    ids = [node.id for node in [*read_tree(root), *read_synced(root)]]
    owners = await documents.claim_pages(list(dict.fromkeys(ids)), workspace_id)
    return {i for i in ids if owners.get(i) == workspace_id}


def owned_loader(load_doc: LoadDoc, owned: set[UUID]) -> LoadDoc:
    """`load_doc` limited to the documents of a workspace: a page, database or synced
    content of another one reads as an empty document. Other documents (the root, comments)
    are left to the caller."""

    async def load(doc_id: str) -> Doc[Any]:
        try:
            item = UUID(doc_id)
        except ValueError:
            return await load_doc(doc_id)
        return await load_doc(doc_id) if item in owned else Doc()

    return load


def workspace_loader(
    documents: DocumentService, load_doc: LoadDoc, workspace_id: UUID | None
) -> LoadDoc:
    """`load_doc` limited to the items of `workspace_id`, for ids read from its root
    document (#480): a page, database or template of another workspace reads as an empty
    document. Ids nobody owns yet are reserved for the workspace, as the tree projection
    does. Other documents (the root, comments) are left to the caller."""
    owned: dict[UUID, bool] = {}

    async def load(doc_id: str) -> Doc[Any]:
        try:
            item = UUID(doc_id)
        except ValueError:
            return await load_doc(doc_id)
        if workspace_id is None:
            return Doc()
        if item not in owned:
            owners = await documents.claim_pages([item], workspace_id)
            owned[item] = owners.get(item) == workspace_id
        return await load_doc(doc_id) if owned[item] else Doc()

    return load


def synced_loader(
    documents: DocumentService,
    load_doc: Callable[[str], Awaitable[Doc[Any]]],
    workspace_id: UUID | None,
) -> LoadSynced:
    """Reads the content of the synced blocks shown in a page of `workspace_id` (ADR 0028).
    A synced content of another workspace is never read: a page cannot show (nor export,
    nor make searchable) what its readers may not read."""

    async def load(sync_id: UUID) -> Node | None:
        if workspace_id is None:
            return None
        found = await documents.get_page(sync_id)
        if found is None or found.workspace_id != workspace_id or found.kind != SYNCED_KIND:
            return None
        return page_content(await load_doc(str(sync_id)))

    return load


async def member_users(
    access: AccessService, identity: IdentityService, workspace_id: UUID
) -> dict[UUID, UserInfo]:
    """The accounts of the members of a workspace, by id."""
    members = await access.members(workspace_id)
    return await identity.users_by_ids([m.user_id for m in members])


async def member_names(
    access: AccessService, identity: IdentityService, workspace_id: UUID
) -> dict[str, str]:
    """Account id → name of the members of a workspace, for person values (never an
    e-mail)."""
    users = await member_users(access, identity, workspace_id)
    return {str(uid): (user.name or "").strip() or tr("Member") for uid, user in users.items()}


@dataclass(slots=True)
class _Shown:
    """What all the rows of a database read to show its template."""

    root: Doc[Any]
    nodes: dict[UUID, PageNode]
    database: Doc[Any]
    template: Node
    names: dict[str, str]
    titles: dict[str, str]
    linked: LinkedColumns
    columns: list[Column]
    reader: ValueReader


class _Entry:
    """What a database shows, being read or read, and the documents it was read from."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.since = time.monotonic()
        self.docs: set[str] = set()
        self.read = False
        self.shown: _Shown | None = None


class RowTemplates:
    """The templates shown by databases (#347), read once for all their rows: their values
    depend on the whole database, which would otherwise be read again for each of them.

    `changed` forgets those read from a document that changes. What depends on nothing
    announced (people's names) is read again after `keep` seconds."""

    def __init__(self, keep: float = 60.0, most: int = 8) -> None:
        self._keep = keep
        self._most = most
        self._entries: dict[tuple[UUID, UUID, tuple[str, ...] | None], _Entry] = {}

    def changed(self, doc_id: str) -> None:
        for key in [k for k, entry in self._entries.items() if doc_id in entry.docs]:
            del self._entries[key]

    async def of(
        self,
        load_doc: LoadDoc,
        workspace_id: UUID,
        database_id: UUID,
        people: People,
        levels: tuple[str, ...] | None,
    ) -> _Shown | None:
        key = (workspace_id, database_id, levels)
        entry = self._entries.get(key)
        if entry is None or time.monotonic() - entry.since > self._keep:
            entry = _Entry()
            self._entries.pop(key, None)
            while len(self._entries) >= self._most:
                del self._entries[next(iter(self._entries))]
            self._entries[key] = entry
        found = entry
        async with found.lock:
            if not found.read:

                async def load(doc_id: str) -> Doc[Any]:
                    found.docs.add(doc_id)
                    return await load_doc(doc_id)

                found.shown = await _shown_template(load, workspace_id, database_id, people, levels)
                found.read = True
            return found.shown


async def _shown_template(
    load_doc: LoadDoc,
    workspace_id: UUID,
    database_id: UUID,
    people: People,
    levels: tuple[str, ...] | None,
) -> _Shown | None:
    root = await load_doc(root_doc_id(workspace_id))
    if levels is not None:
        tree = read_tree(root)
        found = ai_levels(tree, effective_parents(tree))
        root = tree_of(root, {page for page, level in found.items() if level in levels})
    nodes = {node.id: node for node in read_tree(root)}
    database = nodes.get(database_id)
    if database is None or database.kind != "database":
        return None
    database_entry = root_entry(root, database.id)
    raw = database_entry.get(CONTENT_TEMPLATE) if database_entry is not None else None
    try:
        template_id = UUID(raw) if isinstance(raw, str) else None
    except ValueError:
        template_id = None
    template = nodes.get(template_id) if template_id is not None else None
    if template is None or not template.template or template.trashed_at_ms is not None:
        return None
    # The template may inherit from another one (#432): its `{{PARENT}}` expanded first,
    # then filled with the row's values like the rest.
    chain = template_chain(root, template.id)
    contents = {page: dict(page_content(await load_doc(str(page)))) for page in chain}

    def parent_of(page: UUID) -> UUID | None:
        entry = root_entry(root, page)
        raw = entry.get(TEMPLATE_PARENT) if entry is not None else None
        try:
            found = UUID(raw) if isinstance(raw, str) else None
        except ValueError:
            return None
        return found if found in contents else None

    template_content: Node = {
        "type": "doc",
        "content": expand_template(template.id, contents.get, parent_of),
    }
    database_doc = await load_doc(str(database.id))
    names = dict(await people())
    linked = await load_linked(root, database.id, database_doc, load_doc, names)
    shown = database_columns(database_doc, linked)
    columns = [
        Column(p.id, p.name, p.type, tuple((o.id, o.name) for o in p.options)) for p in shown
    ]
    return _Shown(
        root,
        nodes,
        database_doc,
        template_content,
        names,
        page_titles(root),
        linked,
        columns,
        ValueReader(shown),
    )


async def render_row_template_of(
    load_doc: LoadDoc,
    workspace_id: UUID,
    page_id: UUID,
    database_id: UUID,
    people: People,
    levels: tuple[str, ...] | None = None,
    templates: RowTemplates | None = None,
) -> RenderedRowTemplate | None:
    """The template content of a row page (#347) of `database_id`, filled with its values;
    None when the database shows no template of the same workspace. With `levels` (a model
    reads it), computed on the pages whose AI access is one of them: relations, rollups and
    titles leave the others out (#706). `templates`: what the other rows have read."""
    shown = await (templates or RowTemplates()).of(
        load_doc, workspace_id, database_id, people, levels
    )
    row = shown.nodes.get(page_id) if shown is not None else None
    if shown is None or row is None or row.parent_id != database_id:
        return None
    entry = root_entry(shown.root, page_id)
    values = {
        prop.id: value
        for prop, value in page_values(
            shown.database,
            page_id,
            entry,
            shown.names,
            shown.titles,
            shown.linked,
            shown.reader,
        )
    }
    created_by = entry.get("createdBy") if entry is not None else None
    variables = row_variables(
        row.title,
        entry.get("createdAt") if entry is not None else None,
        created_by if isinstance(created_by, str) else None,
        shown.columns,
        values,
        ValueNames(
            person=lambda account: shown.names.get(account) or former_member(),
            page=shown.titles.get,
        ),
    )
    return render_row_template(shown.template, variables)


def ai_loader(load_doc: LoadDoc, workspace_id: UUID, levels: tuple[str, ...]) -> LoadDoc:
    """`load_doc` for what a model reads (#670): a page whose AI access (#112) is not one of
    `levels` reads as an empty document, and so does an id the tree does not name. The
    content of a synced block (ADR 0028) has no level of its own: it is part of each page
    that shows it, whose level applies. Other documents (the root, comments) are left to
    `load_doc`."""
    allowed: dict[UUID, str] | None = None

    async def load(doc_id: str) -> Doc[Any]:
        nonlocal allowed
        try:
            item = UUID(doc_id)
        except ValueError:
            return await load_doc(doc_id)
        if allowed is None:
            root = await load_doc(root_doc_id(workspace_id))
            nodes = read_tree(root)
            allowed = ai_levels(nodes, effective_parents(nodes))
            for synced in read_synced(root):
                allowed.setdefault(synced.id, "all")
        return await load_doc(doc_id) if allowed.get(item, "off") in levels else Doc()

    return load


def page_expander(
    documents: DocumentService,
    load_doc: LoadDoc,
    workspace_id: UUID | None,
    people: People,
    levels: tuple[str, ...] | None = None,
    templates: RowTemplates | None = None,
) -> ExpandPage:
    """Shows in a page's content what it shows from elsewhere: the template content of a
    row (#347), then the synced blocks (ADR 0028). For every read but the editor: exports,
    search, assistant, API. With `levels` (a model reads it), only what comes from pages
    whose AI access is one of them (#670). `templates`: kept between pages."""
    shown = templates if templates is not None else RowTemplates()
    if levels is not None and workspace_id is not None:
        load_doc = ai_loader(load_doc, workspace_id, levels)
    load_synced = synced_loader(documents, load_doc, workspace_id)
    # Templates, databases and their sources are named by the root document (#480).
    load_owned = workspace_loader(documents, load_doc, workspace_id)

    async def expand(content: Node, page_id: UUID) -> Node:
        if workspace_id is not None:
            workspace = workspace_id

            async def render() -> RenderedRowTemplate | None:
                root = await load_doc(root_doc_id(workspace))
                entry = root_entry(root, page_id)
                raw = entry.get("parent") if entry is not None else None
                try:
                    database_id = UUID(raw) if isinstance(raw, str) else None
                except ValueError:
                    database_id = None
                if database_id is None:
                    return None
                return await render_row_template_of(
                    load_owned, workspace, page_id, database_id, people, levels, shown
                )

            content = await expand_template_content(content, render)
        content = await expand_synced(content, load_synced)
        if workspace_id is not None and has_page_list(content):
            # Lists of pages (#93) as they are now, for the reads that do not compute them.
            root = await load_doc(root_doc_id(workspace_id))
            content = await expand_page_lists(content, page_id, root, load_owned, levels)
        return content

    return expand


async def readable_file(
    access: AccessService, files: FileService, user_id: UUID, attachment: AttachmentInfo
) -> bool:
    """Readable if one can read its workspace, or a workspace where a page cites it with a
    granted citation (ADR 0008)."""
    readable = {
        m.workspace_id for m in await access.memberships_of(user_id) if allows(m.role, "read")
    }
    if attachment.workspace_id in readable:
        return True
    return not readable.isdisjoint(await files.referencing_workspaces(attachment.id))
