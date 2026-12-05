"""Pages: export of the content, as Markdown alone or as a zip with the attached files.

The content of a page is read and changed through sync (the page's Yjs document). This
export converts it with the block modules installed on the server, the same way as the
client (`fixtures/blocks`).
"""

import asyncio
import csv
import io
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import UUID

import yaml
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pycrdt import Doc, XmlFragment
from pydantic import BaseModel
from starlette.background import BackgroundTask

from trameo.access import Role
from trameo.api.bootstrap import Services, can_read_file
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.blocks import (
    Node,
    escape_markdown,
    expand_synced,
    export_path,
    file_names,
    fragment_to_json,
)
from trameo.core.attributes import clean_aliases, is_day
from trameo.core.i18n import tr
from trameo.core.planned import DEFAULT_COVER_POSITION
from trameo.documents import (
    CONTENT,
    SYNCED_KIND,
    WHITEBOARD_KIND,
    read_tags,
    read_tree,
    whiteboard_file_ids,
    whiteboard_texts,
)
from trameo.documents.covers import page_cover
from trameo.documents.models import Page
from trameo.documents.properties import (
    page_properties,
    page_values,
    read_properties,
    readable_value,
    root_entry,
)
from trameo.documents.rows import database_rows
from trameo.workspaces import root_doc_id

router = APIRouter(prefix="/pages", tags=["pages"])


class PageInfoOut(BaseModel):
    id: UUID
    workspace_id: UUID
    kind: str
    title: str
    role: Role


async def readable_page(services: Services, user: CurrentUser, page_id: UUID) -> tuple[Page, Role]:
    page = await services.documents.get_page(page_id)
    if page is None:
        raise ApiError(404, "page_not_found", "Page not found")
    try:
        _, role = await require(services, user, page.workspace_id, "read")
    except HTTPException as exc:
        raise ApiError(404, "page_not_found", "Page not found") from exc
    return page, role


@router.get("/{page_id}", operation_id="getPage", responses={404: {"description": "unknown page"}})
async def get_page(page_id: UUID, services: ServicesDep, user: CurrentUser) -> PageInfoOut:
    """The workspace of a page: lets a link open a page of another workspace."""
    page, role = await readable_page(services, user, page_id)
    return PageInfoOut(
        id=page.id, workspace_id=page.workspace_id, kind=page.kind, title=page.title, role=role
    )


class SyncedLocationOut(BaseModel):
    """A page that shows a synced block (ADR 0028)."""

    page_id: UUID
    trashed: bool


@router.get(
    "/{sync_id}/synced-locations",
    operation_id="syncedLocations",
    responses={404: {"description": "unknown synced block"}},
)
async def synced_locations(
    sync_id: UUID, services: ServicesDep, user: CurrentUser
) -> list[SyncedLocationOut]:
    """The pages of the workspace that show a synced block, directly or inside another
    synced block. Known from the search index: a page changed in the last seconds may be
    missing for a moment."""
    content, _ = await readable_page(services, user, sync_id)
    if content.kind != SYNCED_KIND:
        raise ApiError(404, "page_not_found", "Page not found")
    found: list[SyncedLocationOut] = []
    for showing in await services.search.showing(sync_id):
        if showing.synced:
            continue
        page = await services.documents.get_page(showing.page_id)
        if page is not None and page.workspace_id == content.workspace_id:
            found.append(SyncedLocationOut(page_id=page.id, trashed=showing.trashed))
    return found


async def _page_markdown(
    services: Services, user: CurrentUser, page_id: UUID
) -> tuple[Page, Node, str]:
    page, _ = await readable_page(services, user, page_id)
    if page.kind not in ("page", WHITEBOARD_KIND):
        # A folder has no content; exporting a tree will come with the import.
        raise ApiError(404, "not_a_page", "This item is not a page")
    loaded = await services.store.load(str(page_id))
    if page.kind == WHITEBOARD_KIND:
        return (
            page,
            _whiteboard_content(loaded.doc),
            await _whiteboard_markdown(services, page, loaded.doc),
        )
    content: Node = fragment_to_json(loaded.doc.get(CONTENT, type=XmlFragment))
    # Synced blocks show their content at every place (ADR 0028).
    content = await expand_synced(content, services.synced_loader(page.workspace_id))
    # Current titles of the pages of the same workspace, for links between pages. Those of
    # another workspace are not revealed: the link keeps the title stored when inserted.
    pages = await services.documents.list_pages(page.workspace_id)
    titles = {str(other.id): _title(other) for other in pages}
    root = await services.store.load(root_doc_id(page.workspace_id))
    body = services.blocks.to_markdown(
        content, titles.get, lambda other: _aliases(root.doc, other) if other in titles else None
    )
    heading = f"# {escape_markdown(_title(page))}\n"
    if body:
        heading += "\n"
    people = await member_names(services, page.workspace_id)
    return page, content, front_matter(root.doc, page.id, people) + heading + body


def _whiteboard_content(doc: Doc[Any]) -> Node:
    """The images of a whiteboard as image nodes, so that the zip carries their files."""
    return {
        "type": "doc",
        "content": [
            {"type": "image", "attrs": {"fileId": str(file_id), "name": f"image-{file_id}"}}
            for file_id in sorted(whiteboard_file_ids(doc), key=str)
        ],
    }


async def _whiteboard_markdown(services: Services, page: Page, doc: Doc[Any]) -> str:
    """A whiteboard (ADR 0029): its texts as a list, bottom first. The drawing itself is
    exported as an image from the whiteboard (PNG or SVG): the server draws nothing."""
    root = await services.store.load(root_doc_id(page.workspace_id))
    people = await member_names(services, page.workspace_id)
    lines = [f"# {escape_markdown(_title(page))}", ""]
    texts = whiteboard_texts(doc)
    lines.append(f"*{tr('Whiteboard')}*")
    if texts:
        lines.append("")
        lines.extend(f"- {escape_markdown(' '.join(text.split()))}" for text in texts)
    return front_matter(root.doc, page.id, people) + "\n".join(lines) + "\n"


async def member_names(services: Services, workspace_id: UUID) -> dict[str, str]:
    """Account id → name of the members of a workspace, for person values (#23). A member
    without a name shows as "Membre": exports never give an e-mail."""
    members = await services.access.members(workspace_id)
    users = await services.identity.users_by_ids([m.user_id for m in members])
    return {str(uid): (user.name or "").strip() or "Membre" for uid, user in users.items()}


def front_matter(doc: Doc[Any], page_id: UUID, people: dict[str, str] | None = None) -> str:
    """YAML front matter with the page tags and properties (ADR 0014), or "" if none.
    Read back by the Markdown import."""
    data: dict[str, Any] = {}
    tags = read_tags(doc)
    names = {t.id: t.name for t in tags.tags}
    node = next((n for n in read_tree(doc) if n.id == page_id), None)
    if node is not None:
        found = [names[t] for t in tags.resolve(node.tag_ids) if t in names]
        if found:
            data["tags"] = found
    entry = root_entry(doc, page_id)
    if entry is not None:
        # Read back by the import, and by Obsidian (#4).
        aliases = clean_aliases(entry.get("aliases"))
        if aliases:
            data["aliases"] = aliases
        description = entry.get("description")
        if isinstance(description, str) and description.strip():
            data["description"] = description
        journal = entry.get("journal")
        if is_day(journal):
            data["journal"] = journal
    cover = page_cover(doc, page_id)
    if cover is not None:
        # The file path of the archive, or the external address.
        data["cover"] = (
            export_path(cover.file_id, cover.name or "couverture")
            if cover.file_id is not None
            else cover.url
        )
        if cover.position != DEFAULT_COVER_POSITION:
            data["cover_position"] = cover.position
    for prop, value in page_properties(doc, page_id):
        if prop.name in data:
            continue
        if prop.type == "files" and value is not None:
            # Paths in the archive (written by `export_archive`), or the external address.
            data[prop.name] = [
                export_path(i["fileId"], i["name"]) if "fileId" in i else i["url"] for i in value
            ]
            continue
        readable = None if value is None else readable_value(prop, value, people)
        # A property carried empty is written `name:` (ADR 0017): Obsidian reads it back.
        data[prop.name] = None if readable in (None, "", []) else readable
    if not data:
        return ""
    return (
        "---\n"
        + yaml.dump(data, Dumper=_FrontDumper, allow_unicode=True, sort_keys=False)
        + "---\n\n"
    )


class _FrontDumper(yaml.SafeDumper):
    """Writes None as an empty value (`name:`), the Obsidian form of an empty property."""


_FrontDumper.add_representer(
    type(None), lambda dumper, _: dumper.represent_scalar("tag:yaml.org,2002:null", "")
)


def _aliases(doc: Doc[Any], page_id: str) -> list[str]:
    """Other names of a page (#4), for the links chosen by one of them."""
    try:
        entry = root_entry(doc, UUID(page_id))
    except ValueError:
        return []
    return clean_aliases(entry.get("aliases")) if entry is not None else []


def _title(page: Page) -> str:
    return page.title.strip() or tr("Untitled")


def _filename(page: Page, extension: str) -> str:
    return quote(f"{_title(page)}.{extension}".replace("/", "-"))


@router.get(
    "/{page_id}/markdown",
    operation_id="exportPageMarkdown",
    response_class=PlainTextResponse,
    responses={
        200: {"content": {"text/markdown": {}}},
        404: {"description": "unknown page, or an item without content (folder)"},
    },
)
async def export_markdown(
    page_id: UUID, services: ServicesDep, user: CurrentUser
) -> PlainTextResponse:
    page, _, markdown = await _page_markdown(services, user, page_id)
    return PlainTextResponse(
        markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{_filename(page, 'md')}"},
    )


def database_csv(
    root: Doc[Any], db: Doc[Any], database_id: UUID, people: dict[str, str] | None = None
) -> str:
    """A database as CSV (#17): "Name", then its columns in order; one line per row in
    the order of the database, trash excluded. Option names, dates as ISO `start/end`."""
    rows = database_rows(root, database_id)
    columns = read_properties(db)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([tr("Name"), *(c.name for c in columns)])
    for row in rows:
        values = {
            prop.id: readable_value(prop, value, people)
            for prop, value in page_values(db, row.id, root_entry(root, row.id))
        }
        cells: list[str] = [row.title.strip()]
        for column in columns:
            value = values.get(column.id)
            if isinstance(value, list):
                value = ", ".join(str(v) for v in value)
            elif isinstance(value, bool):
                value = tr("Yes") if value else tr("No")
            elif isinstance(value, float) and value.is_integer():
                value = int(value)
            cells.append("" if value is None else str(value))
        writer.writerow(cells)
    return out.getvalue()


@router.get(
    "/{page_id}/csv",
    operation_id="exportDatabaseCsv",
    response_class=PlainTextResponse,
    responses={
        200: {"content": {"text/csv": {}}},
        404: {"description": "unknown item, or not a database"},
    },
)
async def export_csv(page_id: UUID, services: ServicesDep, user: CurrentUser) -> PlainTextResponse:
    page, _ = await readable_page(services, user, page_id)
    if page.kind != "database":
        raise ApiError(404, "not_a_database", "This item is not a database")
    root = await services.store.load(root_doc_id(page.workspace_id))
    db = await services.store.load(str(page_id))
    # BOM: spreadsheets then read the accents correctly.
    people = await member_names(services, page.workspace_id)
    text = "\ufeff" + database_csv(root.doc, db.doc, page_id, people)
    return PlainTextResponse(
        text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_filename(page, 'csv')}"},
    )


@router.get(
    "/{page_id}/archive",
    operation_id="exportPageArchive",
    response_class=FileResponse,
    responses={
        200: {"content": {"application/zip": {}}},
        404: {"description": "unknown page, or an item without content (folder)"},
    },
)
async def export_archive(page_id: UUID, services: ServicesDep, user: CurrentUser) -> FileResponse:
    """The page as Markdown and its attached files (`fichiers/`), in a zip. Files not yet
    uploaded by their original device are missing."""
    page, content, markdown = await _page_markdown(services, user, page_id)
    names = file_names(content)
    root = await services.store.load(root_doc_id(page.workspace_id))
    cover = page_cover(root.doc, page.id)
    if cover is not None and cover.file_id is not None:
        names.setdefault(cover.file_id, set()).add(cover.name or "couverture")
    for prop, value in page_properties(root.doc, page.id):
        if prop.type == "files" and value is not None:
            for item in value:
                if "fileId" in item:
                    names.setdefault(UUID(item["fileId"]), set()).add(item["name"])
    found = await services.files.get_many(names.keys())
    entries: dict[str, Path] = {}
    for file_id, aliases in names.items():
        info = found.get(file_id)
        if info is None:
            continue
        # A page can cite any id: a file of another workspace goes in only if readable.
        if info.workspace_id != page.workspace_id and not await can_read_file(
            services, user.user, info
        ):
            continue
        source = services.files.storage.path(info.sha256)
        for alias in aliases:
            entries[export_path(file_id, alias)] = source
    title = _title(page).replace("/", "-")
    path = await asyncio.to_thread(_write_zip, f"{title}.md", markdown, entries)
    return FileResponse(
        path,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_filename(page, 'zip')}"},
        background=BackgroundTask(os.unlink, path),
    )


def _write_zip(markdown_name: str, markdown: str, entries: dict[str, Path]) -> str:
    fd, name = tempfile.mkstemp(prefix="trameo-export-", suffix=".zip")
    with os.fdopen(fd, "wb") as out, zipfile.ZipFile(out, "w") as archive:
        archive.writestr(markdown_name, markdown, compress_type=zipfile.ZIP_DEFLATED)
        for arcname, source in sorted(entries.items()):
            if source.is_file():
                # Images and videos are already compressed.
                archive.write(source, arcname, compress_type=zipfile.ZIP_STORED)
    return name
