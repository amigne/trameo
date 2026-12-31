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
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pycrdt import Doc, XmlFragment
from pydantic import BaseModel
from starlette.background import BackgroundTask

from trameo.access import Action, Role
from trameo.api.bootstrap import Services, can_read_file
from trameo.api.errors import ApiError
from trameo.api.print_tickets import is_print_ticket
from trameo.api.security import CurrentUser, ServicesDep, bearer_token
from trameo.api.storage import storage_full
from trameo.api.v1.workspaces import require
from trameo.blocks import (
    SYNCED_BLOCK,
    Node,
    escape_markdown,
    export_path,
    file_names,
    fragment_to_json,
)
from trameo.core.attributes import clean_aliases
from trameo.core.disk import DiskFull, open_kept
from trameo.core.i18n import tr
from trameo.core.pause import Pause
from trameo.core.token_scope import for_model
from trameo.documents import CONTENT, SYNCED_KIND
from trameo.documents.cover_gallery import gallery_export_path, gallery_path
from trameo.documents.covers import page_cover
from trameo.documents.linked import load_linked
from trameo.documents.markdown_export import file_name, front_matter
from trameo.documents.models import Page
from trameo.documents.properties import (
    LinkedColumns,
    ValueReader,
    database_columns,
    page_properties,
    page_titles,
    page_values,
    readable_value,
    root_entry,
)
from trameo.documents.row_template import TEMPLATE_CONTENT
from trameo.documents.rows import database_rows
from trameo.documents.tree import tree_of
from trameo.identity import SessionUser
from trameo.jobs.reading import workspace_loader
from trameo.links import LinkedPage
from trameo.pdf import RendererBusy, RenderFailed
from trameo.workspaces import root_doc_id

router = APIRouter(prefix="/pages", tags=["pages"])


class PageInfoOut(BaseModel):
    id: UUID
    workspace_id: UUID
    kind: str
    title: str
    role: Role


async def page_access(
    services: Services,
    user: SessionUser,
    page_id: UUID,
    action: Action = "read",
    *,
    kind: str | None = None,
    missing: ApiError | None = None,
) -> tuple[Page, Role]:
    """The page (of this kind, if given) and the user's role, once allowed to `action` it.
    An unknown page, or one the user cannot read, gives `missing` (404 `page_not_found` by
    default): its existence is not revealed. A role that can read but not `action` gives 403
    `role_forbidden` (#564: one check instead of a read check then a role check)."""
    not_found = missing or ApiError(404, "page_not_found", "Page not found")
    page = await services.documents.get_page(page_id)
    if page is None or (kind is not None and page.kind != kind):
        raise not_found
    _, role = await require(services, user, page.workspace_id, action, missing=not_found)
    return page, role


@router.get("/{page_id}", operation_id="getPage", responses={404: {"description": "unknown page"}})
async def get_page(page_id: UUID, services: ServicesDep, user: CurrentUser) -> PageInfoOut:
    """The workspace of a page: lets a link open a page of another workspace."""
    page, role = await page_access(services, user, page_id)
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
    content, _ = await page_access(services, user, sync_id)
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


class LinkedPageOut(BaseModel):
    """A page linking to the page, or linked from it (#98): by its content (`excerpt`: the
    text around the link) or by a relation property (`excerpt` null). `synced`: the link is
    written in a synced block the page shows (#446)."""

    page_id: UUID
    title: str
    icon: str | None
    kind: Literal["content", "relation"]
    excerpt: str | None
    synced: bool


class PageLinksOut(BaseModel):
    incoming: list[LinkedPageOut]
    outgoing: list[LinkedPageOut]


@router.get(
    "/{page_id}/links",
    operation_id="pageLinks",
    responses={404: {"description": "unknown page"}},
)
async def page_links(page_id: UUID, services: ServicesDep, user: CurrentUser) -> PageLinksOut:
    """The pages linking to a page (`incoming`) and the pages it links to (`outgoing`), by
    title: only pages of its workspace outside the trash. A page linked both by its content
    and by a relation is given once for each. Read from a projection of the documents: a
    link written in the last seconds may be missing for a moment."""
    page, _ = await page_access(services, user, page_id)
    found = await services.links.linked(page.id, page.workspace_id)

    def out(items: list[LinkedPage]) -> list[LinkedPageOut]:
        return [
            LinkedPageOut(
                page_id=i.page_id,
                title=i.title,
                icon=i.icon,
                kind=i.kind,
                excerpt=i.excerpt if i.kind == "content" else None,
                synced=i.synced,
            )
            for i in items
        ]

    return PageLinksOut(incoming=out(found.incoming), outgoing=out(found.outgoing))


def model_levels(request: Request) -> tuple[str, ...] | None:
    """The AI levels a model may read when the MCP server reads for it (#671): what a
    page shows from more restricted pages is left out (#670). None for anyone else."""
    return ("all",) if for_model() else None


async def _page_markdown(
    services: Services, user: SessionUser, page_id: UUID, levels: tuple[str, ...] | None = None
) -> tuple[Page, Node, str]:
    page, _ = await page_access(services, user, page_id)
    # A page in the trash (itself or through an ancestor, #549) has no content to export,
    # and must not be reachable by its id, e.g. through the MCP server (#739).
    if page.in_trash:
        raise ApiError(404, "page_not_found", "Page not found")
    if page.kind != "page":
        # A folder has no content; exporting a tree will come with the import.
        raise ApiError(404, "not_a_page", "This item is not a page")
    loaded = await services.store.load(str(page_id))
    content: Node = fragment_to_json(loaded.doc.get(CONTENT, type=XmlFragment))
    # Synced blocks show their content at every place (ADR 0028), a row its template (#347).
    content = await services.page_expander(page.workspace_id, levels)(content, page.id)
    # Current titles of the pages of the same workspace, for links between pages. Those of
    # another workspace are not revealed: the link keeps the title stored when inserted. A
    # model reads only the titles of pages it may read (#698): a link or mention to a page
    # more restricted than the levels it holds keeps its stored title, as model_levels
    # already leaves out what such pages show (#670).
    pages = await services.documents.list_pages(page.workspace_id)
    shown = pages if levels is None else [other for other in pages if other.ai_access in levels]
    titles = {str(other.id): _title(other) for other in shown}
    root = await services.store.load(root_doc_id(page.workspace_id))
    body = services.blocks.to_markdown(
        content, titles.get, lambda other: _aliases(root.doc, other) if other in titles else None
    )
    heading = f"# {escape_markdown(_title(page))}\n"
    if body:
        heading += "\n"
    people = await services.people(page.workspace_id)
    return page, content, front_matter(root.doc, page.id, people) + heading + body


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
    page_id: UUID, services: ServicesDep, user: CurrentUser, request: Request
) -> PlainTextResponse:
    page, _, markdown = await _page_markdown(services, user, page_id, model_levels(request))
    return PlainTextResponse(
        markdown,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{_filename(page, 'md')}"},
    )


# A cell starting with one of these runs as a formula in a spreadsheet (CSV injection).
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(text: str) -> str:
    """Text a spreadsheet shows as text: a leading `'` neutralizes a formula (OWASP)."""
    return f"'{text}" if text.startswith(_FORMULA_START) else text


def csv_lines(
    root: Doc[Any],
    db: Doc[Any],
    database_id: UUID,
    people: dict[str, str] | None = None,
    linked: LinkedColumns | None = None,
) -> Iterator[str]:
    """A database as CSV (#17): "Name", then its columns in order; one line per row in
    the order of the database, trash excluded. Option names, dates as ISO `start/end`.
    `linked`: its reverse relations (#416) and rollups (#417), left out when not given."""
    rows = database_rows(root, database_id)
    columns = database_columns(db, linked)
    out = io.StringIO()
    writer = csv.writer(out)

    def line(cells: list[str]) -> str:
        out.seek(0)
        out.truncate()
        writer.writerow(cells)
        return out.getvalue()

    yield line([csv_cell(tr("Name")), *(csv_cell(c.name) for c in columns)])
    titles = page_titles(root)
    reader = ValueReader(columns)
    for row in rows:
        values = {
            prop.id: readable_value(prop, value, people, titles)
            for prop, value in page_values(
                db, row.id, root_entry(root, row.id), titles=titles, linked=linked, reader=reader
            )
        }
        cells: list[str] = [csv_cell(row.title.strip())]
        for column in columns:
            value = values.get(column.id)
            if isinstance(value, list):
                value = ", ".join(str(v) for v in value)
            elif isinstance(value, bool):
                value = tr("Yes") if value else tr("No")
            elif isinstance(value, float) and value.is_integer():
                value = int(value)
            if value is None:
                cells.append("")
            elif isinstance(value, int | float):
                # A number stays a number, negative ones included.
                cells.append(str(value))
            else:
                cells.append(csv_cell(str(value)))
        yield line(cells)


def database_csv(*args: Any, **kwargs: Any) -> str:
    """`csv_lines` in one text."""
    return "".join(csv_lines(*args, **kwargs))


@router.get(
    "/{page_id}/csv",
    operation_id="exportDatabaseCsv",
    response_class=PlainTextResponse,
    responses={
        200: {"content": {"text/csv": {}}},
        404: {"description": "unknown item, or not a database"},
    },
)
async def export_csv(
    page_id: UUID, services: ServicesDep, user: CurrentUser, request: Request
) -> PlainTextResponse:
    page, _ = await page_access(services, user, page_id)
    # A database in the trash (itself or through an ancestor, #549) must not be reachable
    # by its id, e.g. through the MCP server (#739).
    if page.in_trash:
        raise ApiError(404, "page_not_found", "Page not found")
    if page.kind != "database":
        raise ApiError(404, "not_a_database", "This item is not a database")
    root = await services.store.load(root_doc_id(page.workspace_id))
    db = await services.store.load(str(page_id))
    # BOM: spreadsheets then read the accents correctly.
    people = await services.people(page.workspace_id)

    async def load_any(doc_id: str) -> Doc[Any]:
        return (await services.store.load(doc_id)).doc

    # The databases read are named by the root document: only the workspace's own (#480).
    load = workspace_loader(services.documents, load_any, page.workspace_id)
    tree = root.doc
    if (levels := model_levels(request)) is not None:
        # For a model, the rows, relations and rollups of the pages it may read (#697).
        allowed = {
            p.id
            for p in await services.documents.list_pages(page.workspace_id)
            if p.ai_access in levels
        }
        tree = tree_of(root.doc, allowed)
    linked = await load_linked(tree, page_id, db.doc, load, people)
    lines = ["\ufeff"]
    pause = Pause()
    for line in csv_lines(tree, db.doc, page_id, people, linked):
        lines.append(line)
        await pause()
    text = "".join(lines)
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
    gallery = gallery_path(cover.gallery) if cover is not None and cover.gallery else None
    if cover is not None and cover.gallery is not None and gallery is not None:
        entries[gallery_export_path(cover.gallery)] = gallery
    # A name valid everywhere: no separator, `..` or control character can take the entry
    # out of the archive's root (#208).
    path = await asyncio.to_thread(_write_zip, f"{file_name(_title(page))}.md", markdown, entries)
    return FileResponse(
        path,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_filename(page, 'zip')}"},
        background=BackgroundTask(os.unlink, path),
    )


def _write_zip(markdown_name: str, markdown: str, entries: dict[str, Path]) -> str:
    fd, name = tempfile.mkstemp(prefix="trameo-export-", suffix=".zip")
    try:
        with open_kept(fd, Path(name).parent) as out, zipfile.ZipFile(out, "w") as archive:
            archive.writestr(markdown_name, markdown, compress_type=zipfile.ZIP_DEFLATED)
            for arcname, source in sorted(entries.items()):
                if source.is_file():
                    # Images and videos are already compressed.
                    archive.write(source, arcname, compress_type=zipfile.ZIP_STORED)
    except DiskFull as exc:
        os.unlink(name)
        raise storage_full() from exc
    except BaseException:
        os.unlink(name)
        raise
    return name


# --- PDF made by the server (#2, ADR 0038) ---------------------------------------------


class PrintContentOut(BaseModel):
    title: str
    icon: str | None
    # ProseMirror JSON of the page, synced blocks replaced by their content.
    content: dict[str, Any]
    # Current titles of the pages of the same workspace, for links between pages.
    titles: dict[str, str]


def _unwrap_synced(node: Node) -> Node:
    """The page with each synced block, and each template content block (#347), replaced
    by the blocks it shows: printed like the rest of the page, without a frame."""
    children = node.get("content")
    if not children:
        return node
    flat: list[Node] = []
    for child in children:
        unwrapped = _unwrap_synced(child)
        if unwrapped.get("type") in (SYNCED_BLOCK, TEMPLATE_CONTENT):
            flat.extend(unwrapped.get("content") or [])
        else:
            flat.append(unwrapped)
    return {**node, "content": flat}


@router.get(
    "/{page_id}/print-content",
    operation_id="getPagePrintContent",
    responses={404: {"description": "unknown page, or an item without content (folder)"}},
)
async def print_content(page_id: UUID, services: ServicesDep, user: CurrentUser) -> PrintContentOut:
    """What the printable page shows: what the rendering service prints."""
    page, _ = await page_access(services, user, page_id)
    # A page in the trash is not exported, as for the Markdown and CSV exports (#871).
    if page.in_trash:
        raise ApiError(404, "page_not_found", "Page not found")
    if page.kind != "page":
        raise ApiError(404, "not_a_page", "This item is not a page")
    loaded = await services.store.load(str(page_id))
    content: Node = fragment_to_json(loaded.doc.get(CONTENT, type=XmlFragment))
    content = await services.page_expander(page.workspace_id)(content, page.id)
    pages = await services.documents.list_pages(page.workspace_id)
    icon = page.icon if page.icon and not page.icon.startswith("icon:") else None
    return PrintContentOut(
        title=page.title,
        icon=icon,
        content=dict(_unwrap_synced(content)),
        titles={str(other.id): _title(other) for other in pages},
    )


@router.get(
    "/{page_id}/pdf",
    operation_id="exportPagePdf",
    response_class=Response,
    responses={
        200: {"content": {"application/pdf": {}}},
        404: {"description": "unknown page, or an item without content (folder)"},
        409: {"description": "the server does not make PDFs (setting, or service down)"},
        502: {"description": "the rendering service failed"},
        503: {"description": "too many PDFs being made"},
    },
)
async def export_pdf(
    page_id: UUID, request: Request, services: ServicesDep, user: CurrentUser
) -> Response:
    """The page as a PDF, made by the rendering service with the print style sheet."""
    if user.token is not None and is_print_ticket(bearer_token(request) or ""):
        raise ApiError(403, "session_required", "Not available with a print ticket")
    page, _ = await page_access(services, user, page_id)
    # A page in the trash is not exported, as for the Markdown and CSV exports (#871).
    if page.in_trash:
        raise ApiError(404, "page_not_found", "Page not found")
    if page.kind != "page":
        raise ApiError(404, "not_a_page", "This item is not a page")
    settings = await services.instance.get()
    if settings.pdf_export != "server" or not await services.pdf.available():
        raise ApiError(409, "pdf_server_unavailable", "The server does not make PDFs")
    ticket = services.print_tickets.issue(user.user.id, page.workspace_id)
    language = request.headers.get("accept-language", "")[:200]
    try:
        pdf = await services.pdf.render(str(page_id), ticket, language)
    except RendererBusy as exc:
        raise ApiError(
            503, "pdf_busy", "Too many PDFs are being made", headers={"Retry-After": "10"}
        ) from exc
    except RenderFailed as exc:
        raise ApiError(502, "pdf_failed", "The PDF could not be made") from exc
    finally:
        services.print_tickets.drop(ticket)
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{_filename(page, 'pdf')}"},
    )
