"""Whiteboards (ADR 0029): the document format, search, export and attached files."""

from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from pycrdt import Doc, Map

from tests.conftest import Account
from trameo.documents import (
    whiteboard_file_ids,
    whiteboard_text,
    whiteboard_texts,
    write_whiteboard,
)
from trameo.documents.tree import NewItem, add_items
from trameo.documents.whiteboard import ELEMENTS

IMAGE = UUID("0b6c6c3e-2f0f-4c66-9a38-3f6c1f0f9d11")


def _board() -> Doc[Any]:
    doc: Doc[Any] = Doc()
    write_whiteboard(
        doc,
        [
            {
                "id": "t",
                "type": "text",
                "index": "a2",
                "text": "Quokka\nwrapped",
                "originalText": "Quokka wrapped",
            },
            {"id": "f", "type": "frame", "index": "a0", "name": "Sprint", "x": 0, "y": 0},
            {
                "id": "r",
                "type": "rectangle",
                "index": "a1",
                "points": [[0, 0], [10, 5]],
                "frameId": None,
            },
            {"id": "i", "type": "image", "index": "a3", "fileId": str(IMAGE), "status": "saved"},
            {"id": "bad", "type": "image", "index": "a4", "fileId": "not-a-uuid"},
        ],
    )
    return doc


def test_document_format() -> None:
    doc = _board()
    assert whiteboard_texts(doc) == ["Sprint", "Quokka wrapped"]
    assert whiteboard_text(doc) == "Sprint\nQuokka wrapped"
    assert whiteboard_file_ids(doc) == {IMAGE}
    rect = doc.get(ELEMENTS, type=Map)["r"]
    assert isinstance(rect, Map)
    # Integers are written as numbers the client reads (not BigInt), nulls left out.
    assert rect["points"] == [[0.0, 0.0], [10.0, 5.0]]
    assert isinstance(doc.get(ELEMENTS, type=Map)["f"]["x"], float)
    assert "frameId" not in rect
    # A page has no whiteboard text.
    assert whiteboard_text(Doc()) == ""


async def test_search_and_export(app: FastAPI, client: httpx.AsyncClient, admin: Account) -> None:
    services = app.state.services
    services.indexer.delay = 0.05
    board_id = uuid4()
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    add_items(root, [NewItem(board_id, "whiteboard", "Roadmap")], None)
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    await services.hub.apply_server_update(str(board_id), _board().get_update())
    await services.projector.flush()
    await services.indexer.flush()
    await services.indexer.catch_up()
    await services.indexer.flush()

    found = await client.get(
        "/api/v1/search",
        params={"q": "quokka", "workspace_id": admin.workspace_id},
        headers=admin.headers,
    )
    assert found.status_code == 200, found.text
    assert "Roadmap" in [hit["title"] for hit in found.json()["hits"]]

    exported = await client.get(f"/api/v1/pages/{board_id}/markdown", headers=admin.headers)
    assert exported.status_code == 200, exported.text
    assert exported.text.endswith("# Roadmap\n\n*Whiteboard*\n\n- Sprint\n- Quokka wrapped\n")

    # The images of the board are its attached files.
    await services.references.flush()
    assert await services.files.page_refs(board_id) == {IMAGE}
