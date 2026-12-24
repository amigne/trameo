"""Lists of pages computed when a page is read (#93): child pages, pages with a tag or a
property value, recent changes, open tasks; written as they are into exports."""

from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from pycrdt import Doc, Map

from tests.conftest import Account, MakeAccount
from tests.test_page_links import _page_doc, _paragraph, _settle, _text, _write
from trameo.blocks import BlockRegistry, installed_modules
from trameo.core.planned import PlannedValue
from trameo.documents.page_lists import (
    MAX_LISTS,
    expand_page_lists,
    listed_pages,
    open_tasks,
    open_tasks_of,
)
from trameo.documents.properties import database_columns
from trameo.documents.tree import NewItem, add_items, read_tags


def _task(text: str, **attrs: Any) -> dict[str, Any]:
    return {
        "type": "taskItem",
        "attrs": {"checked": False, **attrs},
        "content": [_paragraph(_text(text))],
    }


def _tasks(*items: dict[str, Any]) -> dict[str, Any]:
    return {"type": "taskList", "content": list(items)}


def _list(kind: str, **attrs: Any) -> dict[str, Any]:
    return {"type": "pageList", "attrs": {"list": kind, **attrs}}


HOME, A, B, C, FOLDER, D, OLD, TEMPLATE = (uuid4() for _ in range(8))


def _root() -> Doc[Any]:
    root: Doc[Any] = Doc()
    add_items(
        root,
        [
            NewItem(HOME, "page", "Accueil", edited_ms=1000),
            NewItem(
                A,
                "page",
                "Alpha",
                parent_id=HOME,
                tags=("voyage",),
                edited_ms=5000,
                properties=(PlannedValue("Statut", "select", "Fait"),),
            ),
            NewItem(B, "page", "Bêta", parent_id=HOME, edited_ms=3000),
            NewItem(C, "page", "Gamma", parent_id=B, tags=("voyage",), edited_ms=4000),
            NewItem(FOLDER, "folder", "Dossier"),
            NewItem(
                D,
                "page",
                "Delta",
                parent_id=FOLDER,
                tags=("voyage",),
                edited_ms=2000,
                properties=(PlannedValue("Statut", "select", "À faire"),),
            ),
            NewItem(OLD, "page", "Ancienne", parent_id=HOME, edited_ms=9000),
            NewItem(TEMPLATE, "page", "Modèle", parent_id=HOME, template=True, edited_ms=9500),
        ],
        None,
    )
    root.get("pages", type=Map)[str(OLD)]["trashedAt"] = 1.0
    return root


def _titles(pages: list[Any]) -> list[str]:
    return [p.title for p in pages]


def test_lists_children_tagged_and_recent_pages() -> None:
    root = _root()
    assert _titles(listed_pages(root, "children", HOME)) == ["Alpha", "Bêta"]
    assert _titles(listed_pages(root, "children", HOME, source=B)) == ["Gamma"]
    [tag] = read_tags(root).tags
    tagged = listed_pages(root, "tagged", HOME, prop="tags", value=str(tag.id))
    # In tree order, the page under a folder included.
    assert _titles(tagged) == ["Alpha", "Gamma", "Delta"]
    [status] = [p for p in database_columns(root) if p.name == "Statut"]
    done = next(o.id for o in status.options if o.name == "Fait")
    assert _titles(listed_pages(root, "tagged", HOME, prop=status.id, value=done)) == ["Alpha"]
    assert listed_pages(root, "tagged", HOME, prop=status.id, value=None) == []
    # The last changed first; the page itself, trash and templates left out.
    assert _titles(listed_pages(root, "recent", HOME, limit=3)) == ["Alpha", "Gamma", "Bêta"]
    assert _titles(listed_pages(root, "recent", A, limit=2)) == ["Gamma", "Bêta"]


def test_open_tasks_of_a_content() -> None:
    content = {
        "type": "doc",
        "content": [
            _tasks(
                _task("Réserver  le train", due="2027-05-10", assignee="Ana"),
                _task("Fait", checked=True),
                _task("Annulé", status="cancelled"),
                _task("En cours", status="doing"),
                _task(""),
            )
        ],
    }
    assert open_tasks_of(content) == [
        ("Réserver le train", "2027-05-10", "Ana"),
        ("En cours", None, None),
    ]


async def test_open_tasks_across_pages() -> None:
    root = _root()
    docs = {
        str(A): _page_doc(_tasks(_task("A1"), _task("A2", checked=True))),
        str(C): _page_doc(_tasks(_task("C1"), _task("C2"))),
        str(D): _page_doc(_tasks(_task("D1"))),
        str(OLD): _page_doc(_tasks(_task("Dans la corbeille"))),
    }

    async def load(doc_id: str) -> Doc[Any]:
        return docs.get(doc_id) or Doc()

    found = await open_tasks(root, load, limit=10)
    assert [(t.page_title, t.text) for t in found] == [
        ("Alpha", "A1"),
        ("Gamma", "C1"),
        ("Gamma", "C2"),
        ("Delta", "D1"),
    ]
    under_b = await open_tasks(root, load, scope=B, limit=10)
    assert [t.text for t in under_b] == ["C1", "C2"]
    assert len(await open_tasks(root, load, limit=2)) == 2


def test_markdown_of_a_list_written_into_the_block() -> None:
    page = str(uuid4())
    content = {
        "type": "doc",
        "content": [
            _list("children", items=[{"id": page, "title": "Alpha"}]),
            _list(
                "tasks", items=[{"id": page, "title": "Alpha", "text": "A1", "due": "2027-05-10"}]
            ),
            _list("recent"),
        ],
    }
    markdown = BlockRegistry(installed_modules()).to_markdown(content, {page: "Alpha*"}.get)
    assert markdown == (f"- [Alpha\\*](/p/{page})\n\n- A1 📅 2027-05-10 — [Alpha\\*](/p/{page})\n")


async def test_lists_in_exports_and_the_tasks_api(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    shared = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Lis"})
    workspace_id, root_id = shared.json()["id"], shared.json()["root_doc_id"]
    reader = await make_account(workspace_id, "viewer")
    root = _root()
    await _write(app, root_id, root)
    await _write(
        app,
        str(HOME),
        _page_doc(_list("children"), _list("tasks", limit=5), _list("recent", limit=2)),
    )
    await _write(app, str(A), _page_doc(_tasks(_task("A1"))))
    await _write(app, str(C), _page_doc(_tasks(_task("C1", due="2027-05-10"))))
    await _settle(app, workspace_id)

    markdown = await client.get(f"/api/v1/pages/{HOME}/markdown", headers=reader.headers)
    assert markdown.status_code == 200, markdown.text
    body = markdown.text
    assert f"- [Alpha](/p/{A})\n- [Bêta](/p/{B})" in body
    assert f"- A1 — [Alpha](/p/{A})\n- C1 📅 2027-05-10 — [Gamma](/p/{C})" in body
    assert f"- [Alpha](/p/{A})\n- [Gamma](/p/{C})" in body

    url = f"/api/v1/workspaces/{workspace_id}/tasks"
    listed = await client.get(url, headers=reader.headers, params={"page_id": str(B)})
    assert listed.status_code == 200, listed.text
    assert listed.json()["tasks"] == [
        {
            "page_id": str(C),
            "page_title": "Gamma",
            "text": "C1",
            "due": "2027-05-10",
            "assignee": None,
        }
    ]
    stranger = await client.post("/api/v1/workspaces", headers=reader.headers, json={"name": "X"})
    other = await client.get(
        f"/api/v1/workspaces/{stranger.json()['id']}/tasks", headers=admin.headers
    )
    assert other.status_code == 404
    assert UUID(listed.json()["tasks"][0]["page_id"]) == C


async def test_lists_read_by_a_model_follow_ai_access() -> None:
    """A model reads only what it may read (#112, #670): "Off" pages and, for a model that
    is not local, "Local models only" pages are left out of lists and open tasks."""
    root = _root()
    pages = root.get("pages", type=Map)
    pages[str(FOLDER)]["aiAccess"] = "off"  # Delta inherits it
    pages[str(C)]["aiAccess"] = "local"
    docs = {
        str(A): _page_doc(_tasks(_task("A1"))),
        str(C): _page_doc(_tasks(_task("C1"))),
        str(D): _page_doc(_tasks(_task("D1"))),
    }

    async def load(doc_id: str) -> Doc[Any]:
        return docs.get(doc_id) or Doc()

    [tag] = read_tags(root).tags
    tagged = {"prop": "tags", "value": str(tag.id)}
    assert _titles(listed_pages(root, "tagged", HOME, **tagged)) == ["Alpha", "Gamma", "Delta"]
    cloud = ("all",)
    local = ("all", "local")
    assert _titles(listed_pages(root, "tagged", HOME, levels=cloud, **tagged)) == ["Alpha"]
    assert _titles(listed_pages(root, "tagged", HOME, levels=local, **tagged)) == [
        "Alpha",
        "Gamma",
    ]
    assert _titles(listed_pages(root, "children", B, levels=cloud)) == []
    assert [t.text for t in await open_tasks(root, load, limit=10, levels=cloud)] == ["A1"]
    assert [t.text for t in await open_tasks(root, load, limit=10, levels=local)] == [
        "A1",
        "C1",
    ]


async def test_documents_read_by_a_model_follow_ai_access() -> None:
    """Content shown from another page (synced, row templates) is read through a loader
    that gives an empty document for a page the model may not read (#670)."""
    from trameo.documents.tree import read_tree
    from trameo.jobs.reading import ai_loader
    from trameo.workspaces import root_doc_id

    workspace = uuid4()
    root = _root()
    root.get("pages", type=Map)[str(FOLDER)]["aiAccess"] = "off"
    docs = {root_doc_id(workspace): root, str(A): _page_doc(_tasks(_task("A1")))}
    docs[str(D)] = _page_doc(_tasks(_task("D1")))

    async def load(doc_id: str) -> Doc[Any]:
        return docs.get(doc_id) or Doc()

    sync_id = uuid4()
    root.get("synced", type=Map)[str(sync_id)] = Map({"createdAt": 1.0})
    docs[str(sync_id)] = _page_doc(_tasks(_task("S1")))
    read = ai_loader(load, workspace, ("all",))
    assert await read(str(sync_id)) is docs[str(sync_id)]  # a synced content
    assert await read(str(A)) is docs[str(A)]
    assert await read(str(D)) is not docs[str(D)]  # under an "Off" folder
    assert await read(str(uuid4())) is not None  # unknown to the tree: empty
    assert await read(root_doc_id(workspace)) is root
    assert {n.id for n in read_tree(root)} >= {A, D}


async def test_a_page_read_loads_each_document_once() -> None:
    """#677: several task lists on one page scan the workspace, but each document is
    loaded only once for the whole read."""
    root = _root()
    docs = {
        str(A): _page_doc(_tasks(_task("A1"))),
        str(C): _page_doc(_tasks(_task("C1"))),
        str(D): _page_doc(_tasks(_task("D1"))),
    }
    loaded: list[str] = []

    async def load(doc_id: str) -> Doc[Any]:
        loaded.append(doc_id)
        return docs.get(doc_id) or Doc()

    content = {
        "type": "doc",
        "content": [_list("tasks"), _list("tasks"), _list("children", pageId=str(HOME))],
    }
    out = await expand_page_lists(content, HOME, root, load)
    assert loaded, "the task lists should have scanned the workspace"
    assert len(loaded) == len(set(loaded)), "a document was loaded more than once"
    task_blocks = [n for n in out["content"] if n["attrs"]["list"] == "tasks"]
    assert all(b["attrs"]["items"] for b in task_blocks)


async def test_only_the_first_lists_of_a_page_are_computed() -> None:
    """#677: past MAX_LISTS blocks, a list is left without items."""
    root = _root()

    async def load(doc_id: str) -> Doc[Any]:
        return Doc()

    blocks = [_list("children", pageId=str(HOME)) for _ in range(MAX_LISTS + 2)]
    out = await expand_page_lists({"type": "doc", "content": blocks}, A, root, load)
    computed = out["content"]
    assert all(b["attrs"]["items"] for b in computed[:MAX_LISTS])
    assert all(b["attrs"]["items"] == [] for b in computed[MAX_LISTS:])
