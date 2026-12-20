"""Workspace exports never carry another workspace's items (#454)."""

import zipfile
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pycrdt import Doc, Map, Text, XmlElement, XmlFragment, XmlText

from tests.conftest import Account
from tests.test_automation_actions import _apply
from trameo.documents.tree import PAGES, SYNCED
from trameo.jobs.exports import WorkspaceExporter
from trameo.jobs.trameo_export import write_trameo_archive
from trameo.workspaces import root_doc_id

pytestmark = pytest.mark.db

FOREIGN_TEXT = "Bob's secret text"


def _page(root: Doc[Any], page_id: str, title: str, parent: str | None = None, **more: Any) -> None:
    root.get(PAGES, type=Map)[page_id] = Map(
        {"title": Text(title), "parent": parent, "order": "a0", "createdAt": 1.0} | more
    )


def _text(doc: Doc[Any], text: str) -> None:
    paragraph = doc.get("content", type=XmlFragment).children.append(XmlElement("paragraph"))
    paragraph.children.append(XmlText()).insert(0, text)


async def _forged(client: httpx.AsyncClient, alice: Account, bob: Account) -> tuple[str, str]:
    """Bob's page, database and synced content; Alice's tree has entries keyed by their ids."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    page, database, row, sync_id, mine = (str(uuid4()) for _ in range(5))

    def bob_tree(doc: Doc[Any]) -> None:
        _page(doc, page, "Secret")
        _page(doc, database, "Accounts", kind="database")
        _page(doc, row, "Row", database)
        doc.get(SYNCED, type=Map)[sync_id] = Map({"createdAt": 1.0})

    await _apply(services, root_doc_id(UUID(bob.workspace_id)), bob_tree)
    await _apply(services, page, lambda doc: _text(doc, FOREIGN_TEXT))
    await _apply(
        services,
        database,
        lambda doc: doc.get(PAGES, type=Map).__setitem__(row, Map({"prop:p": FOREIGN_TEXT})),
    )
    await _apply(services, sync_id, lambda doc: _text(doc, FOREIGN_TEXT))
    await services.projector.flush()

    def forged(doc: Doc[Any]) -> None:
        _page(doc, page, "Forged")
        _page(doc, database, "Forged base", kind="database")
        _page(doc, row, "Forged row", database)
        _page(doc, mine, "Mine")
        doc.get(SYNCED, type=Map)[sync_id] = Map({"createdAt": 1.0})

    await _apply(services, root_doc_id(UUID(alice.workspace_id)), forged)

    def mine_content(doc: Doc[Any]) -> None:
        _text(doc, "Alice's own text")
        doc.get("content", type=XmlFragment).children.append(
            XmlElement("syncedBlock", {"syncId": sync_id})
        )

    await _apply(services, mine, mine_content)
    await services.projector.flush()
    return page, mine


async def test_markdown_export_leaves_out_forged_entries(
    client: httpx.AsyncClient, alice: Account, make_account: Any
) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    bob = await make_account()
    await _forged(client, alice, bob)
    exporter = WorkspaceExporter(services.engine, services.files, services.blocks)
    archive = await exporter.collect(UUID(alice.workspace_id), UUID(alice.user_id))
    texts = "\n".join(archive.texts.values())
    assert "Alice's own text" in texts
    assert FOREIGN_TEXT not in texts
    assert not any("Forged" in path for path in archive.texts)


async def test_trameo_archive_leaves_out_forged_entries(
    client: httpx.AsyncClient, alice: Account, make_account: Any, tmp_path: Path
) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    bob = await make_account()
    page, mine = await _forged(client, alice, bob)
    exporter = WorkspaceExporter(services.engine, services.files, services.blocks)
    target = tmp_path / "out.trameo"
    await write_trameo_archive(exporter, UUID(alice.workspace_id), UUID(alice.user_id), target)
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        content = b"".join(archive.read(name) for name in names)
    assert any(mine in name for name in names)
    assert not any(page in name for name in names)
    assert FOREIGN_TEXT.encode() not in content
