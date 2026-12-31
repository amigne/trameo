"""Export of a whole workspace as a Trameo archive (#11, ADR 0034), run by the worker.

Reads every document of the workspace as stored, writes it out with
`trameo.transfer.workspace_archive`, then adds the files the documents cite and the
manifest. The zip is written through a temporary file next to its target.
"""

import asyncio
import contextlib
import json
import os
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from trameo import __version__
from trameo.comments import comments_doc_id, read_threads, whole
from trameo.core.disk import open_kept
from trameo.documents import read_tree
from trameo.documents.tree import read_synced
from trameo.jobs.reading import member_users, owned_ids, readable_file
from trameo.transfer.workspace_archive import (
    MANIFEST,
    ROOT,
    ArchivedDocument,
    ArchivedFile,
    ArchivedPerson,
    Manifest,
    comments_path,
    document_path,
    encode_doc,
    file_path,
    mentioned_ids,
    state_path,
    unknown_roots,
)
from trameo.workspaces import root_doc_id

if TYPE_CHECKING:
    from trameo.jobs.exports import WorkspaceExporter

# Progress is saved every this many documents.
_PROGRESS_STEP = 25


def _json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def _add_file(out: zipfile.ZipFile, source: Path, path: str) -> bool:
    """Adds a stored file as is (images and videos are already compressed); False if its
    content is missing."""
    if not source.is_file():
        return False
    out.write(source, path, zipfile.ZIP_STORED)
    return True


async def write_trameo_archive(
    exporter: WorkspaceExporter,
    workspace_id: UUID,
    user_id: UUID,
    target: Path,
    progress: Any = None,
) -> tuple[int, dict[str, Any]]:
    """Writes the archive to `target`; returns its size and the report of the export."""
    root = (await exporter.store.load(root_doc_id(workspace_id))).doc
    # Only the workspace's own items: never another workspace's through a forged entry.
    owned = await owned_ids(exporter.documents, workspace_id, root)
    tree = [node for node in read_tree(root) if node.id in owned]
    kinds = {str(node.id): node.kind for node in tree}
    kinds.update(
        {
            str(node.id): "synced"
            for node in read_synced(root)
            if node.id in owned and str(node.id) not in kinds
        }
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".export-", suffix=".zip", dir=target.parent)
    documents: list[ArchivedDocument] = []
    commented: list[str] = []
    cited: set[UUID] = set()
    unknown: set[str] = set()
    try:
        with open_kept(fd, target.parent) as raw, zipfile.ZipFile(raw, "w") as out:

            def add(doc_id: str, data: dict[str, Any]) -> None:
                out.writestr(document_path(doc_id), _json(data), zipfile.ZIP_DEFLATED)

            encoded = encode_doc(root)
            unknown.update(unknown_roots(root))
            cited |= mentioned_ids(encoded)
            add(ROOT, encoded)
            documents.append(ArchivedDocument(ROOT, ROOT))
            total = len(kinds)
            for done, (doc_id, kind) in enumerate(kinds.items(), start=1):
                doc = (await exporter.store.load(doc_id)).doc
                data = encode_doc(doc)
                unknown.update(unknown_roots(doc))
                # A folder has no document of its own.
                if data:
                    cited |= mentioned_ids(data)
                    add(doc_id, data)
                    documents.append(ArchivedDocument(doc_id, kind))
                if kind == "page" and await _comments(exporter, out, doc_id, doc):
                    commented.append(doc_id)
                if progress is not None and (done % _PROGRESS_STEP == 0 or done == total):
                    await progress(done, total)
            files = await _files(exporter, cited - {UUID(d) for d in kinds}, workspace_id, user_id)
            stored = []
            for info in files:
                source = exporter.files.storage.path(info.sha256)
                if await asyncio.to_thread(_add_file, out, source, file_path(str(info.id))):
                    stored.append(info)
            workspace = await exporter.workspace_name(workspace_id)
            manifest = Manifest(
                workspace_id=str(workspace_id),
                name=workspace,
                trameo=__version__,
                exported_at=datetime.now(UTC).isoformat(timespec="seconds"),
                documents=tuple(documents),
                files=tuple(ArchivedFile(str(f.id), f.name, f.media_type, f.size) for f in stored),
                people=tuple(await _people(exporter, workspace_id)),
                default_page_width=await exporter.page_width(workspace_id),
                comments=tuple(commented),
            )
            out.writestr(MANIFEST, _json(manifest.as_json()), zipfile.ZIP_DEFLATED)
        os.replace(name, target)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(name)
        raise
    count = {kind: sum(1 for k in kinds.values() if k == kind) for kind in set(kinds.values())}
    report = {
        "pages": count.get("page", 0),
        "databases": count.get("database", 0),
        "folders": count.get("folder", 0),
        "files": len(manifest.files),
        "missing_files": 0,
        "unknown": sorted(unknown),
    }
    return (await asyncio.to_thread(target.stat)).st_size, report


async def _comments(
    exporter: WorkspaceExporter, out: zipfile.ZipFile, page_id: str, page: Any
) -> bool:
    """Adds the comments of a page (#1237), and the page as Yjs stores it when some are on
    its passages; False when it has none."""
    doc = (await exporter.store.load(comments_doc_id(UUID(page_id)))).doc
    threads = read_threads(doc)
    if not threads:
        return False
    out.writestr(comments_path(page_id), _json(encode_doc(doc)), zipfile.ZIP_DEFLATED)
    if any(thread.anchor is not None for thread in threads):
        out.writestr(state_path(page_id), whole(page).get_update(), zipfile.ZIP_DEFLATED)
    return True


async def _files(
    exporter: WorkspaceExporter, ids: set[UUID], workspace_id: UUID, user_id: UUID
) -> list[Any]:
    """The attached files among the ids the documents mention: those of the workspace,
    and those of another workspace the person exporting may read."""
    found = await exporter.files.get_many(ids)
    kept = []
    for info in found.values():
        if info.workspace_id == workspace_id or await readable_file(
            exporter.access, exporter.files, user_id, info
        ):
            kept.append(info)
    return sorted(kept, key=lambda f: str(f.id))


async def _people(exporter: WorkspaceExporter, workspace_id: UUID) -> list[ArchivedPerson]:
    """The members, to find them again on import by their e-mail address."""
    users = await member_users(exporter.access, exporter.identity, workspace_id)
    return [
        ArchivedPerson(str(uid), (u.name or "").strip(), u.email or "")
        for uid, u in sorted(users.items(), key=lambda pair: str(pair[0]))
    ]


__all__ = ["write_trameo_archive"]
