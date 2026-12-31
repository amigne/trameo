"""Import of a Trameo archive (#11, ADR 0034) into a new workspace.

Run by the import runner (`trameo.api.importer`), like the other imports, in the API
process where the sync hub lives. Every item of the tree, document and file gets a new
id, and every mention of the old ones is rewritten: the same archive can be imported
again, on the same instance too. People are matched to accounts by e-mail address; their
rights are not carried over (the new workspace has only its owner).

Writing follows the order of the other imports: files, documents, then the root document
(the tree), so that no link is ever left dangling.
"""

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from trameo.api.bootstrap import NOBODY
from trameo.comments import comments_doc_id, read_threads, restored
from trameo.core.i18n import tr
from trameo.documents.covers import cover_ref_key
from trameo.files import QuotaExceeded, TooLarge
from trameo.transfer import Archive, ArchiveError, ImportInfo
from trameo.transfer.workspace_archive import (
    ROOT,
    ROOT_TYPES,
    Manifest,
    decode_doc,
    decode_state,
    file_path,
    read_comments,
    read_document,
    read_manifest,
    read_state,
    remap,
    remap_in_place,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

    from trameo.api.bootstrap import Services

# Documents compress well: an archive may be read up to 10 times this many times its size
# once uncompressed (`trameo.transfer.archive.MAX_RATIO`), within its overall bound.
_RATIO = 5
_CHUNK = 1024**2


def open_archive(path: Path) -> Archive:
    """The archive, with the uncompressed budget of a Trameo archive."""
    return Archive(path, archive_size=_RATIO * path.stat().st_size)


def _decoded(
    data: dict[str, Any],
    ids: dict[str, str],
    extract: Callable[[Any], set[UUID]],
    state: bytes | None = None,
) -> tuple[bytes, frozenset[UUID]]:
    """A document of the archive, as an update, and the files it cites. With its `state`,
    the places of its comments are kept."""
    doc = decode_state(state, data) if state is not None else None
    if doc is None:
        doc = decode_doc(remap(data, ids))
    else:
        with doc.transaction():
            for name, kind in ROOT_TYPES.items():
                if name in data:
                    remap_in_place(doc.get(name, type=kind), ids)
    return doc.get_update(), frozenset(extract(doc))


def _comments(data: dict[str, Any], ids: dict[str, str]) -> Any:
    """The comments of a page of the archive, as a document; None if there are too many."""
    return restored(decode_doc(remap(data, ids)))


def check_archive(path: Path) -> Manifest:
    """Reads the manifest, before anything is created. Raises `ArchiveError`."""
    with open_archive(path) as archive:
        return read_manifest(archive)


def _kinds(root: dict[str, Any]) -> list[str]:
    """Kind of each item of the tree (missing: a page)."""
    entries = root.get("pages", {}).get("map", {})
    kinds = []
    for entry in entries.values() if isinstance(entries, dict) else ():
        fields = entry.get("map", {}) if isinstance(entry, dict) else {}
        kind = fields.get("kind", {}).get("value") if isinstance(fields, dict) else None
        kinds.append(kind if isinstance(kind, str) and kind else "page")
    return kinds


def _tree_ids(root: dict[str, Any]) -> set[str]:
    """Items of the tree and synced contents: their ids are global, like the pages'."""
    ids: set[str] = set()
    for name in ("pages", "synced"):
        entries = root.get(name, {}).get("map", {})
        if isinstance(entries, dict):
            ids.update(str(k).lower() for k in entries)
    return ids


async def _chunks(archive: Archive, path: str) -> AsyncIterator[bytes]:
    entry = archive.get(path)
    if entry is None:
        return
    stream = await asyncio.to_thread(entry.open)
    try:
        while chunk := await asyncio.to_thread(stream.read, _CHUNK):
            yield chunk
    finally:
        stream.close()


class TrameoTask:
    """What the runner holds for a Trameo import: the uploaded archive."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.archive: Archive | None = None

    async def close(self) -> None:
        if self.archive is not None:
            self.archive.close()
        await asyncio.to_thread(self.path.unlink, missing_ok=True)

    async def write(
        self,
        services: Services,
        job: ImportInfo,
        progress: Callable[[int, int], Awaitable[None]],
    ) -> dict[str, Any]:
        workspace = await services.workspaces.get(job.workspace_id)
        if workspace is None:
            raise ArchiveError("The workspace no longer exists", code="workspace_gone")
        self.archive = archive = await asyncio.to_thread(open_archive, self.path)
        manifest = await asyncio.to_thread(read_manifest, archive)
        root = await asyncio.to_thread(read_document, archive, ROOT)
        if root is None:
            raise ArchiveError("This Trameo archive is damaged", code="trameo_archive_invalid")
        warnings: list[str] = []
        writer = job.user_id or NOBODY

        # New ids for everything global: items of the tree, documents, files, workspace.
        ids: dict[str, str] = {manifest.workspace_id: str(workspace.id)}
        for old in (
            _tree_ids(root)
            | {d.id for d in manifest.documents if d.id != ROOT}
            | {f.id for f in manifest.files}
        ):
            ids[old.lower()] = str(uuid4())
        # People: the account with the same e-mail address, among the importer and the
        # accounts sharing a workspace with them; any other address reads as missing, so
        # an archive cannot tell whether it has an account (#465).
        known = await services.access.co_members(job.user_id) if job.user_id else set()
        found: list[str] = []
        missing: list[str] = []
        for person in manifest.people:
            account = await services.identity.find_by_email(person.email) if person.email else None
            label = person.name or person.email
            if account is None or account.id not in known:
                missing.append(label)
                continue
            found.append(label)
            if str(account.id) != person.id:
                ids[person.id.lower()] = str(account.id)

        documents = [d for d in manifest.documents if d.id != ROOT]
        total = len(manifest.files) + len(documents) + len(manifest.comments) + 1
        done = 0
        await services.imports.update(job.id, phase="files", total=total, done=0)
        uploaded = 0
        for file in manifest.files:
            if archive.get(file_path(file.id)) is None:
                warnings.append(tr("Missing file, ignored: {name}", name=file.name))
            else:
                try:
                    await services.files.upload(
                        workspace.id,
                        UUID(ids[file.id]),
                        name=file.name,
                        media_type=file.media_type,
                        chunks=_chunks(archive, file_path(file.id)),
                        user_id=job.user_id,
                        # The files of an import count like uploads (#524).
                        quota=services.settings.storage_quota_bytes,
                    )
                    uploaded += 1
                except TooLarge:
                    warnings.append(tr("File too large, ignored: {name}", name=file.name))
                except QuotaExceeded:
                    warnings.append(
                        tr("Storage quota used up, file ignored: {name}", name=file.name)
                    )
            done += 1
            await progress(done, total)

        await services.imports.update(job.id, phase="pages")
        # The files each cites, not the documents: an archive holds thousands.
        written: dict[UUID, frozenset[UUID]] = {}
        extract = services.references.extract
        brought = {UUID(ids[f.id.lower()]) for f in manifest.files}
        for document in documents:
            data = await asyncio.to_thread(read_document, archive, document.id)
            if data is None:
                warnings.append(tr("Missing page, left empty: {id}", id=document.id))
            else:
                state = await asyncio.to_thread(read_state, archive, document.id)
                update, cited = await asyncio.to_thread(_decoded, data, ids, extract, state)
                new_id = ids[document.id]
                # A file the archive lacks was not readable where it was made (or it was
                # written by hand): the importer does not make it so.
                services.references.refuse(UUID(new_id), cited - brought)
                await services.hub.apply_server_update(new_id, update, writer)
                written[UUID(new_id)] = cited
            done += 1
            await progress(done, total)

        await services.imports.update(job.id, phase="tree")
        tree, cited = await asyncio.to_thread(_decoded, root, ids, services.covers.extract)
        services.covers.refuse(cover_ref_key(workspace.id), cited - brought)
        await services.hub.apply_server_update(workspace.root_doc_id, tree, writer)
        await services.projector.flush()
        # File references found before the tree had no workspace.
        for page_id, cited in written.items():
            services.references.notify(page_id, cited, writer)
        # The comments (#1237), once their pages are in the tree.
        in_tree = _tree_ids(root)
        for page in manifest.comments:
            data = await asyncio.to_thread(read_comments, archive, page)
            if data is not None and page in in_tree:
                comments = await asyncio.to_thread(_comments, data, ids)
                if comments is None:
                    warnings.append(tr("Too many comments on a page, left out: {id}", id=page))
                else:
                    page_id = UUID(ids[page])
                    # Known before they are written: they are not new, and notify nobody.
                    await services.comments.project(page_id, read_threads(comments), ())
                    await services.hub.apply_server_update(
                        comments_doc_id(page_id), comments.get_update(), writer
                    )
            done += 1
            await progress(done, total)
        await progress(total, total)
        kinds = _kinds(root)
        return {
            "folder_id": None,
            "pages": kinds.count("page"),
            "databases": kinds.count("database"),
            "folders": kinds.count("folder"),
            "files": uploaded,
            "imported_blocks": 0,
            "tags": [],
            "people_found": found[:200],
            "people_missing": missing[:200],
            "warnings": warnings[:500],
        }


__all__ = ["TrameoTask", "check_archive", "open_archive"]
