"""Export of a whole workspace, run by the worker: Markdown (#12, ADR 0029), HTML (#101,
ADR 0064; a page or a folder alone too), or a Trameo archive (#11, ADR 0034, `trameo_export`).

Reads the documents as stored (the hub writes every change to the database), converts
each page with the block modules, and writes a zip: the tree as directories and `.md`
files, the attached files in a `fichiers/` directory beside the pages that cite them.
"""

import asyncio
import logging
import os
import tempfile
import time
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID

from pycrdt import Doc
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.access import AccessService
from trameo.blocks import BlockRegistry, Node, export_path, file_names
from trameo.blocks.core import page_href
from trameo.blocks.registry import installed_modules
from trameo.core.attributes import clean_aliases
from trameo.core.disk import DiskFull, open_kept
from trameo.core.errors import unexpected
from trameo.core.i18n import current_language, language_of, speaking, tr
from trameo.core.page_width import DEFAULT_PAGE_WIDTH, PageWidth
from trameo.documents import DocumentService
from trameo.documents.cover_gallery import gallery_export_path, gallery_path
from trameo.documents.covers import ICON_EXPORT_NAME, icon_file_id, page_cover
from trameo.documents.html_export import (
    HtmlScope,
    children_list,
    crumbs,
    database_html,
    document,
    index_page,
    page_foot,
    page_head,
    title_of,
)
from trameo.documents.linked import load_linked
from trameo.documents.markdown_export import (
    ExportedItem,
    ExportLayout,
    RootFacts,
    database_table,
    export_layout,
    file_name,
    front_matter,
    is_row,
    rewrite_links,
)
from trameo.documents.properties import (
    LinkedColumns,
    ValueReader,
    database_columns,
    page_properties,
    read_properties,
    root_entry,
)
from trameo.documents.search_text import page_content
from trameo.files import FileService
from trameo.identity import IdentityService
from trameo.jobs.reading import (
    member_names,
    owned_ids,
    owned_loader,
    page_expander,
    readable_file,
)
from trameo.sync import DocStore
from trameo.transfer.exports import STALLED, ExportJobs
from trameo.workspaces import WorkspaceService, root_doc_id

logger = logging.getLogger(__name__)

# Progress is saved every this many pages.
_PROGRESS_STEP = 25


@dataclass(slots=True)
class WorkspaceArchive:
    """What goes in the archive: Markdown texts and attached files, by path."""

    texts: dict[str, str] = field(default_factory=dict)
    files: dict[str, Path] = field(default_factory=dict)
    directories: set[str] = field(default_factory=set)
    pages: int = 0
    folders: int = 0
    missing_files: int = 0


class WorkspaceExporter:
    def __init__(
        self,
        engine: AsyncEngine,
        files: FileService,
        blocks: BlockRegistry | None = None,
    ) -> None:
        self.engine = engine
        self.store = DocStore(engine)
        self.documents = DocumentService(engine)
        self.access = AccessService(engine)
        self.identity = IdentityService(engine)
        self.files = files
        self.blocks = blocks or BlockRegistry(installed_modules())

    async def workspace_name(self, workspace_id: UUID) -> str:
        workspace = await WorkspaceService(self.engine).get(workspace_id)
        return workspace.name if workspace is not None else "Trameo"

    async def page_width(self, workspace_id: UUID) -> PageWidth:
        """Width of the new pages of the workspace (#1039)."""
        workspace = await WorkspaceService(self.engine).get(workspace_id)
        return workspace.default_page_width if workspace is not None else DEFAULT_PAGE_WIDTH

    async def export_name(self, workspace_id: UUID, page_id: UUID | None) -> str:
        """The title of the page exported, or the name of the workspace."""
        if page_id is None:
            return await self.workspace_name(workspace_id)
        page = await self.documents.get_page(page_id)
        return (page.title.strip() if page is not None else "") or tr("Untitled")

    async def language_of(self, user_id: UUID) -> str | None:
        """The language of the words added to an HTML export: that of its author."""
        user = await self.identity.get_user(user_id)
        return language_of(user.preferences.locale) if user is not None else None

    async def _people(self, workspace_id: UUID) -> dict[str, str]:
        """Account id → name of the members, for person values (exports never give an
        e-mail; same rule as the page export)."""
        return await member_names(self.access, self.identity, workspace_id)

    async def collect(
        self,
        workspace_id: UUID,
        user_id: UUID,
        progress: Any = None,
        html: HtmlScope | None = None,
    ) -> WorkspaceArchive:
        """Everything the archive holds: Markdown, or HTML when `html` says what of the
        workspace. `progress(done, total)` is awaited as it goes."""
        root = (await self.store.load(root_doc_id(workspace_id))).doc
        layout = (
            export_layout(root)
            if html is None
            else export_layout(
                root,
                extension=".html",
                folder_files=True,
                top=html.page_id,
                below=html.subpages,
                reserved=("index",) if html.page_id is None else (),
            )
        )
        facts = RootFacts.of(root)
        # Only the workspace's own items: never another workspace's through a forged entry.
        owned = await owned_ids(self.documents, workspace_id, root)
        people = await self._people(workspace_id)
        # An export of a part names the pages it links to outside of it too.
        named = layout if html is None or html.page_id is None else export_layout(root)
        titles = {str(i.node.id): i.node.title.strip() or tr("Untitled") for i in named.items}

        def aliases(page_id: str) -> list[str] | None:
            if page_id not in titles:
                return None
            entry = root_entry(root, UUID(page_id))
            return clean_aliases(entry.get("aliases")) if entry is not None else []

        async def load_any(doc_id: str) -> Doc[Any]:
            return (await self.store.load(doc_id)).doc

        load_doc = owned_loader(load_any, owned)

        async def known_people() -> dict[str, str]:
            return people

        expand = page_expander(self.documents, load_doc, workspace_id, known_people)
        out = WorkspaceArchive()
        # (directory, file id) → names under which the pages of that directory cite it.
        cited: dict[tuple[str, UUID], set[str]] = defaultdict(set)
        databases: dict[UUID, Doc[Any]] = {}
        linked_columns: dict[UUID, LinkedColumns] = {}
        readers: dict[UUID, tuple[ValueReader, ValueReader]] = {}

        async def readers_of(database_id: UUID) -> tuple[ValueReader, ValueReader]:
            """Those of the rows of a database: all their values, and their files."""
            if database_id not in readers:
                columns = database_columns(
                    await database_doc(database_id), await linked_of(database_id)
                )
                files = [c for c in columns if c.type == "files"]
                readers[database_id] = (ValueReader(columns), ValueReader(files))
            return readers[database_id]

        own = read_properties(root)
        root_reader = ValueReader(own)
        root_files = ValueReader([p for p in own if p.type == "files"])

        async def database_doc(database_id: UUID) -> Doc[Any]:
            if database_id not in databases:
                databases[database_id] = await load_doc(str(database_id))
            return databases[database_id]

        async def linked_of(database_id: UUID) -> LinkedColumns:
            """Reverse relations (#416) and rollups (#417) of a database, computed once."""
            if database_id not in linked_columns:
                linked_columns[database_id] = await load_linked(
                    root,
                    database_id,
                    await database_doc(database_id),
                    lambda doc_id: database_doc(UUID(doc_id)),
                    people,
                )
            return linked_columns[database_id]

        pages = _HtmlPages(html, layout, titles, owned) if html is not None else None
        if pages is not None and pages.whole:
            pages.workspace = await self.workspace_name(workspace_id)
            out.texts["index.html"] = index_page(layout, pages.workspace)
        written = [i for i in layout.items if i.path is not None and i.node.id in owned]
        total = len(written)
        done = 0
        for item in layout.items:
            if item.node.id not in owned:
                continue
            if item.path is None:
                out.directories.add(item.directory)
                out.folders += 1
                continue
            path = item.path
            directory = path.rpartition("/")[0]
            values: Doc[Any] | None = None
            linked: LinkedColumns | None = None
            reader, files = root_reader, root_files
            if is_row(item, layout) and item.parent_id is not None:
                values = await database_doc(item.parent_id)
                linked = await linked_of(item.parent_id)
                reader, files = await readers_of(item.parent_id)
            head = (
                front_matter(
                    root,
                    item.node.id,
                    people,
                    identity=True,
                    values=values,
                    linked=linked,
                    facts=facts,
                    reader=reader,
                )
                if pages is None
                else page_head(root, item, facts, people, values, linked, reader)
            )
            body = ""
            content: Node | None = None
            # Links between pages, relative to this file.
            href = partial(layout.href if pages is None else pages.href, path)
            if item.node.kind == "folder":
                pass
            elif item.node.kind == "database" and pages is not None:
                body = database_html(
                    root,
                    await database_doc(item.node.id),
                    item.node.id,
                    href,
                    people,
                    await linked_of(item.node.id),
                )
            elif item.node.kind == "database":
                body = database_table(
                    root,
                    await database_doc(item.node.id),
                    item.node.id,
                    href,
                    people,
                    await linked_of(item.node.id),
                )
            else:
                content = page_content(await load_doc(str(item.node.id)))
                content = await expand(content, item.node.id)
                content = rewrite_links(content, href)
                body = (
                    self.blocks.to_markdown(content, titles.get, aliases, href)
                    if pages is None
                    else self.blocks.to_html(content, titles.get, aliases, href)
                )
            if pages is not None:
                out.texts[path] = pages.document(root, item, head, body)
            else:
                out.texts[path] = head + body if body else head or "\n"
            if item.node.kind == "folder":
                out.folders += 1
            else:
                out.pages += 1
            for file_id, names in self._cited_files(root, item, content, values, files).items():
                cited[(directory, file_id)] |= names
            # A cover shipped with Trameo (#29) goes in beside the page.
            cover = page_cover(root, item.node.id)
            gallery = gallery_path(cover.gallery) if cover and cover.gallery else None
            if cover is not None and cover.gallery is not None and gallery is not None:
                prefix = f"{directory}/" if directory else ""
                out.files[prefix + gallery_export_path(cover.gallery)] = gallery
            done += 1
            if progress is not None and (done % _PROGRESS_STEP == 0 or done == total):
                await progress(done, total)
        await self._add_files(out, cited, workspace_id, user_id)
        return out

    @staticmethod
    def _cited_files(
        root: Doc[Any],
        item: ExportedItem,
        content: Node | None,
        values: Doc[Any] | None,
        reader: ValueReader,
    ) -> dict[UUID, set[str]]:
        """Files the page cites: its content, its cover, its icon, its file properties."""
        names = file_names(content) if content is not None else {}
        cover = page_cover(root, item.node.id)
        if cover is not None and cover.file_id is not None:
            names.setdefault(cover.file_id, set()).add(cover.name or "couverture")
        icon = icon_file_id(item.node.icon)
        if icon is not None:
            names.setdefault(icon, set()).add(ICON_EXPORT_NAME)
        carried = (
            page_properties(values, item.node.id, root_entry(root, item.node.id), reader=reader)
            if values is not None
            else page_properties(root, item.node.id, reader=reader)
        )
        for prop, value in carried:
            if prop.type == "files" and value is not None:
                for entry in value:
                    if "fileId" in entry:
                        names.setdefault(UUID(entry["fileId"]), set()).add(entry["name"])
        return names

    async def _add_files(
        self,
        out: WorkspaceArchive,
        cited: dict[tuple[str, UUID], set[str]],
        workspace_id: UUID,
        user_id: UUID,
    ) -> None:
        found = await self.files.get_many({file_id for _, file_id in cited})
        allowed: dict[UUID, bool] = {}
        for (directory, file_id), names in cited.items():
            info = found.get(file_id)
            if info is None:
                # Not yet uploaded by the device it was added on.
                out.missing_files += 1
                continue
            if file_id not in allowed:
                # A page can cite any id: a file of another workspace goes in only if the
                # person who asked for the export may read it.
                allowed[file_id] = info.workspace_id == workspace_id or await readable_file(
                    self.access, self.files, user_id, info
                )
            if not allowed[file_id]:
                continue
            source = self.files.storage.path(info.sha256)
            prefix = f"{directory}/" if directory else ""
            for name in names:
                out.files[prefix + export_path(file_id, name)] = source


class _HtmlPages:
    """The files of an HTML export around the content of its pages."""

    def __init__(
        self, scope: HtmlScope, layout: ExportLayout, titles: dict[str, str], owned: set[UUID]
    ) -> None:
        self.layout = layout
        self.titles = titles
        self.public_url = (scope.public_url or "").rstrip("/")
        self.whole = scope.page_id is None
        self.workspace: str | None = None
        self.below: dict[UUID, list[ExportedItem]] = defaultdict(list)
        for item in layout.items:
            if item.parent_id is not None and item.node.id in owned:
                self.below[item.parent_id].append(item)

    def href(self, path: str, page_id: str, anchor: str | None = None) -> str:
        """The file of a page, else its address in the application; "" when it has none:
        the link is then written as text."""
        found = self.layout.href(path, page_id, anchor)
        if found is not None:
            return found
        known = self.public_url and page_id in self.titles
        return self.public_url + page_href(page_id, anchor) if known else ""

    def document(self, root: Doc[Any], item: ExportedItem, head: str, body: str) -> str:
        below = [] if item.node.kind == "database" else self.below[item.node.id]
        parts = (head, body, children_list(self.layout, item, below), page_foot(root, item))
        return document(
            title_of(item),
            "\n".join(part for part in parts if part),
            crumbs(self.layout, item, self.workspace),
        )


def write_zip(archive: WorkspaceArchive, target: Path, top: str = "") -> int:
    """Writes the archive to `target` (through a temporary file); returns its size.
    `top` is a directory holding everything (unzipped, it is an Obsidian vault)."""
    prefix = f"{top}/" if top else ""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".export-", suffix=".zip", dir=target.parent)
    try:
        with open_kept(fd, target.parent) as raw, zipfile.ZipFile(raw, "w") as out:
            for directory in sorted(archive.directories):
                # Empty folders stay visible.
                if not any(p.startswith(directory + "/") for p in archive.texts):
                    out.writestr(prefix + directory + "/", b"")
            for path, text in sorted(archive.texts.items()):
                out.writestr(prefix + path, text, compress_type=zipfile.ZIP_DEFLATED)
            for path, source in sorted(archive.files.items()):
                if source.is_file():
                    # Images and videos are already compressed.
                    out.write(source, prefix + path, compress_type=zipfile.ZIP_STORED)
        os.replace(name, target)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return target.stat().st_size


async def run_export(
    jobs: ExportJobs,
    exporter: WorkspaceExporter,
    job_id: UUID,
    exports_dir: Path,
    public_url: str | None = None,
    default_locale: str | None = None,
) -> None:
    """Runs one export and records its outcome. `public_url`: the address of the
    application, for the links of an HTML export to pages it does not hold;
    `default_locale`: that of the instance, for a person who chose none."""
    job = await jobs.get(job_id)
    if job is None or job.status != "pending":
        return
    await jobs.update(job_id, status="running")

    async def progress(done: int, total: int) -> None:
        await jobs.update(job_id, done=done, total=total)

    target = exports_dir / f"{job_id}.zip"
    try:
        if job.format == "trameo":
            from trameo.jobs.trameo_export import write_trameo_archive

            size, report = await write_trameo_archive(
                exporter, job.workspace_id, job.user_id, target, progress
            )
        else:
            scope = (
                HtmlScope(job.page_id, job.subpages, public_url) if job.format == "html" else None
            )
            language = (
                await exporter.language_of(job.user_id) or language_of(default_locale)
                if scope
                else current_language()
            )
            with speaking(language):
                archive = await exporter.collect(job.workspace_id, job.user_id, progress, scope)
            top = file_name(await exporter.export_name(job.workspace_id, job.page_id))
            size = await asyncio.to_thread(write_zip, archive, target, top)
            report = {
                "pages": archive.pages,
                "folders": archive.folders,
                "files": len(archive.files),
                "missing_files": archive.missing_files,
            }
    except DiskFull as exc:
        await jobs.update(job_id, status="failed", error=exc.message, error_code=exc.code)
        return
    except BaseException as exc:
        if not unexpected(exc):
            raise
        logger.exception("export %s failed", job_id)
        await jobs.update(
            job_id,
            status="failed",
            error=str(exc)[:1000] or type(exc).__name__,
            error_code="export_failed",
        )
        return
    await jobs.update(job_id, status="done", size=size, report=report)


def remove_archives(exports_dir: Path, keep: set[UUID]) -> int:
    """Deletes the archives no export wants any more (expired, failed, deleted), and the
    temporary files a stopped worker left."""
    removed = 0
    if not exports_dir.is_dir():
        return 0
    old = time.time() - STALLED.total_seconds()
    for path in exports_dir.iterdir():
        if not path.is_file():
            continue
        try:
            wanted = UUID(path.name.removesuffix(".zip")) in keep
        except ValueError:
            # Being written, unless it is old.
            wanted = path.stat().st_mtime > old
        if not wanted:
            path.unlink(missing_ok=True)
            removed += 1
    return removed


__all__ = [
    "ExportLayout",
    "WorkspaceArchive",
    "WorkspaceExporter",
    "remove_archives",
    "run_export",
    "write_zip",
]
