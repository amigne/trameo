"""Core automation actions on pages (#249): the document operations, and a run that
chains them, each one using the output of the one before."""

import itertools
import json
import time
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text, XmlFragment

from tests.conftest import Account
from trameo.automations import Draft
from trameo.blocks.content import fragment_to_json, write_fragment
from trameo.documents.automation_ops import (
    MAX_TEMPLATE_BLOCKS,
    MAX_TEMPLATE_SIZE,
    OperationError,
    change_tags,
    check_tasks,
    create_page,
    expand_template,
    insert_blocks,
    move_page,
    render_template,
    set_values,
    trash_page,
)
from trameo.documents.properties import PROPERTIES, root_entry
from trameo.documents.tree import PAGES, read_tags, read_tree
from trameo.workspaces.service import root_doc_id

PROP = str(uuid4())
VARS = {"date": "2026-12-10", "time": "09:00", "title": "Weekly", "author": "Ana"}
ME = uuid4()


def _p(text: str) -> dict[str, Any]:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}] if text else []}


def _h(text: str, level: int = 2) -> dict[str, Any]:
    return {
        "type": "heading",
        "attrs": {"level": level},
        "content": [{"type": "text", "text": text}],
    }


def _tasks(*items: tuple[str, bool]) -> dict[str, Any]:
    return {
        "type": "taskList",
        "content": [
            {"type": "taskItem", "attrs": {"checked": checked}, "content": [_p(text)]}
            for text, checked in items
        ],
    }


def _page_doc(*blocks: dict[str, Any]) -> Doc[Any]:
    doc: Doc[Any] = Doc()
    write_fragment(doc.get("content", type=XmlFragment), {"content": list(blocks)})
    return doc


def _blocks(doc: Doc[Any]) -> list[dict[str, Any]]:
    return list(fragment_to_json(doc.get("content", type=XmlFragment)).get("content", []))


def _texts(doc: Doc[Any]) -> list[str]:
    def plain(node: dict[str, Any]) -> str:
        if node.get("type") == "text":
            return str(node["text"])
        return "".join(plain(c) for c in node.get("content", []))

    return [plain(b) for b in _blocks(doc)]


def _root(*pages: tuple[UUID, dict[str, Any]]) -> Doc[Any]:
    doc: Doc[Any] = Doc()
    entries = doc.get(PAGES, type=Map)
    for index, (page_id, fields) in enumerate(pages):
        entries[str(page_id)] = Map(
            {
                "kind": "page",
                "parent": None,
                "order": f"a{index}",
                "title": Text(str(fields.pop("title", ""))),
                "trashedAt": None,
                **fields,
            }
        )
    return doc


def test_render_template_with_parent_and_variables() -> None:
    parent, child = uuid4(), uuid4()
    contents = {
        parent: {"content": [_p("Agenda for {{title}}")]},
        child: {"content": [_h("Meeting of {{date}}"), _p("{{PARENT}}"), _p("by {{author}}")]},
    }
    parents = {child: parent, parent: child}  # a cycle stops at the template itself
    blocks = render_template(child, contents.get, parents.get, VARS)
    doc = _page_doc(*blocks)
    assert _texts(doc) == ["Meeting of 2026-12-10", "Agenda for Weekly", "by Ana"]


def test_parent_expansion_is_bounded() -> None:
    # #456: ten templates, each repeating {{PARENT}} ten times, would give 10^10 blocks.
    chain = [uuid4() for _ in range(10)]
    contents = {page: {"content": [_p("{{PARENT}}"), _p("own")] * 10} for page in chain}
    parents = {child: parent for parent, child in itertools.pairwise(chain)}
    start = time.perf_counter()
    blocks = expand_template(chain[-1], contents.get, parents.get)
    # Wide margins (#561): the bounds catch the blow-up, not a slow CI machine.
    assert time.perf_counter() - start < 2
    assert 0 < len(blocks) <= MAX_TEMPLATE_BLOCKS
    # Only {{PARENT}} lines, ten deep: nothing to copy, and no endless walk either.
    empty = {page: {"content": [_p("{{PARENT}}")] * 10} for page in chain}
    start = time.perf_counter()
    assert expand_template(chain[-1], empty.get, parents.get) == []
    assert time.perf_counter() - start < 2


def test_parent_expansion_is_bounded_by_size() -> None:
    """#522: one large block, repeated through a chain of templates each holding
    {{PARENT}} twice, counts for its size, not as one block."""
    items = [{"type": "listItem", "content": [_p(f"item {n} " + "x" * 40)]} for n in range(3000)]
    large = {"type": "bulletList", "content": items}
    chain = [uuid4() for _ in range(13)]
    contents: dict[UUID, Any] = {chain[0]: {"content": [large]}}
    contents |= {page: {"content": [_p("{{PARENT}}")] * 2} for page in chain[1:]}
    parents = {child: parent for parent, child in itertools.pairwise(chain)}
    start = time.perf_counter()
    blocks = expand_template(chain[-1], contents.get, parents.get)
    assert time.perf_counter() - start < 8  # wide (#561): catches the blow-up only
    size = sum(len(json.dumps(b, ensure_ascii=False, separators=(",", ":"))) for b in blocks)
    assert 0 < len(blocks) < 2**12
    assert size <= MAX_TEMPLATE_SIZE


def test_insert_blocks() -> None:
    doc = _page_doc(_p("intro"), _h("Notes"), _p("a"), _h("Sub", 3), _p("b"), _h("Next"), _p("c"))
    insert_blocks(doc, [_p("first")], "start")
    insert_blocks(doc, [_p("last")], "end")
    insert_blocks(doc, [_p("under notes")], "heading", "notes")
    assert _texts(doc) == [
        "first", "intro", "Notes", "a", "Sub", "b", "under notes", "Next", "c", "last",
    ]  # fmt: skip
    with pytest.raises(OperationError):
        insert_blocks(doc, [_p("x")], "heading", "Missing")


def test_check_tasks() -> None:
    doc = _page_doc(_tasks(("a", False)), _h("Today"), _tasks(("b", False), ("c", True)))
    changed, update = check_tasks(doc, True, "Today")
    assert changed == 1
    assert update is not None
    lists = [b for b in _blocks(doc) if b["type"] == "taskList"]
    assert [i["attrs"]["checked"] for i in lists[0]["content"]] == [False]
    assert [i["attrs"]["checked"] for i in lists[1]["content"]] == [True, True]
    changed, _ = check_tasks(doc, False)
    assert changed == 2


def test_a_page_cannot_be_moved_under_a_template() -> None:
    page, template, folder = uuid4(), uuid4(), uuid4()
    root = _root(
        (page, {"title": "P"}),
        (template, {"title": "T", "template": True}),
        (folder, {"title": "F", "kind": "folder"}),
    )
    with pytest.raises(OperationError):
        move_page(root, page, template)
    # A real folder is still a valid parent.
    move_page(root, page, folder)
    assert next(n for n in read_tree(root) if n.id == page).parent_id == folder


def test_a_page_moved_leaves_the_reading_list_and_the_scratchpad() -> None:
    item, note = uuid4(), uuid4()
    saved = {"savedUrl": "https://example.org/", "savedAt": 5.0, "readAt": None}
    root = _root(
        (item, {"title": "I", **saved}), (note, {"title": "N", "scratchpad": "2026-12-31"})
    )
    for page in (item, note):
        assert move_page(root, page, None)
        entry = root_entry(root, page)
        assert entry is not None
        assert not {"savedUrl", "savedAt", "readAt", "scratchpad"} & set(entry.keys())


def test_tags_move_trash_and_values() -> None:
    a, b, folder = uuid4(), uuid4(), uuid4()
    root = _root(
        (a, {"title": "A"}), (b, {"title": "B"}), (folder, {"title": "F", "kind": "folder"})
    )
    change_tags(root, a, ["urgent", "Work"], [], ME)
    change_tags(root, a, [" work "], ["urgent"], ME)
    names = {t.id: t.name for t in read_tags(root).tags}
    tagged = [
        names[i]
        for i in read_tags(root).resolve(next(n for n in read_tree(root) if n.id == a).tag_ids)
    ]
    assert tagged == ["Work"]
    move_page(root, a, folder)
    moved = next(n for n in read_tree(root) if n.id == a)
    assert moved.parent_id == folder
    with pytest.raises(OperationError):
        move_page(root, folder, a)
    trash_page(root, b)
    assert next(n for n in read_tree(root) if n.id == b).trashed_at_ms is not None
    assert trash_page(root, b) is None

    with root.transaction():
        root.get(PROPERTIES, type=Map)[PROP] = Map(
            {"name": "Status", "type": "text", "order": "a0"}
        )
    set_values(root, a, {"Status": "done"}, [], ME)
    entry = root_entry(root, a)
    assert entry is not None
    assert entry[f"prop:{PROP}"] == "done"
    assert entry["editedBy"] == str(ME)


def test_create_page_from_template_chain() -> None:
    top, template, folder = uuid4(), uuid4(), uuid4()
    root = _root(
        (
            top,
            {
                "title": "Top",
                "template": True,
                "icon": "📅",
                "tag:t1": True,
                "propOrder": ["b", "a"],
            },
        ),
        (
            template,
            {
                "title": "Meeting of {{date}}",
                "template": True,
                "templateParent": str(top),
                "description": "Notes",
            },
        ),
        (folder, {"title": "Meetings", "kind": "folder"}),
    )
    page_id, title, update = create_page(
        root, title="", parent=folder, template_id=template, created_by=ME, variables=VARS
    )
    assert update
    assert title == "Meeting of 2026-12-10"
    entry = root_entry(root, page_id)
    assert entry is not None
    assert (entry["icon"], entry["description"], entry["tag:t1"]) == ("📅", "Notes", True)
    # The order of its properties too (#396).
    assert entry["propOrder"] == ["b", "a"]
    assert entry.get("template") is None
    assert entry["createdBy"] == str(ME)
    with pytest.raises(OperationError):
        create_page(
            root, title="x", parent=uuid4(), template_id=None, created_by=ME, variables=VARS
        )


# --- A run that chains the actions ------------------------------------------------------


async def _apply(services: Any, doc_id: str, change: Any) -> None:
    source = await services.load_doc(doc_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    before = doc.get_state()
    with doc.transaction():
        change(doc)
    await services.hub.apply_server_update(doc_id, doc.get_update(before), None)


pytestmark = pytest.mark.db


async def test_actions_chained(app: FastAPI, client: httpx.AsyncClient, admin: Account) -> None:
    services = app.state.services
    shared = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Flows"})
    workspace_id = UUID(shared.json()["id"])
    root_id = root_doc_id(workspace_id)
    template, folder, archive = uuid4(), uuid4(), uuid4()

    def tree(doc: Doc[Any]) -> None:
        pages = doc.get(PAGES, type=Map)
        for page_id, fields in (
            (template, {"title": "Review {{date}}", "template": True}),
            (folder, {"title": "Reviews", "kind": "folder"}),
            (archive, {"title": "Archive", "kind": "folder"}),
        ):
            pages[str(page_id)] = Map(
                {
                    "kind": fields.get("kind", "page"),
                    "parent": None,
                    "order": f"a{len(pages)}",
                    "title": Text(str(fields["title"])),
                    "trashedAt": None,
                    **({"template": True} if fields.get("template") else {}),
                }
            )
        doc.get(PROPERTIES, type=Map)[PROP] = Map({"name": "Status", "type": "text", "order": "a0"})

    await _apply(services, root_id, tree)

    def template_content(doc: Doc[Any]) -> None:
        write_fragment(
            doc.get("content", type=XmlFragment),
            {"content": [_h("Done"), _tasks(("ship", False), ("test", False)), _h("Next")]},
        )

    await _apply(services, str(template), template_content)
    await services.projector.flush()

    def action(step_id: str, name: str, **config: Any) -> dict[str, Any]:
        return {"id": step_id, "type": "action", "action": name, "config": config}

    page = "{{steps.create.page_id}}"
    automation = await services.automations.create(
        workspace_id,
        UUID(admin.user_id),
        Draft(
            name="Weekly review",
            trigger={"type": "core.manual"},
            steps=[
                action("create", "core.create_page", folder=str(folder), template=str(template)),
                action(
                    "insert",
                    "core.insert_blocks",
                    page=page,
                    position="heading",
                    heading="Done",
                    markdown="Written by **{{trigger.who}}**",
                ),
                action("props", "core.set_properties", page=page, values={"Status": "draft"}),
                action("check", "core.check_tasks", page=page, checked=True, heading="Done"),
                action("tags", "core.change_tags", page=page, add="weekly, review"),
                action("move", "core.move_page", page=page, folder=str(archive)),
            ],
        ),
    )
    run = await services.automations.start(
        automation.id, {"who": "Ana"}, triggered_by=UUID(admin.user_id)
    )
    await services.automations.run_due()
    done = await services.automations.get_run(run.id)
    assert done.state == "succeeded", (done.error, done.log)
    root = await services.load_doc(root_id)
    new = next(n for n in read_tree(root) if n.title.startswith("Review 2"))
    assert new.parent_id == archive
    names = {t.id: t.name for t in read_tags(root).tags}
    assert sorted(names[i] for i in read_tags(root).resolve(new.tag_ids)) == ["review", "weekly"]
    entry = root_entry(root, new.id)
    assert entry is not None
    assert entry[f"prop:{PROP}"] == "draft"
    content = await services.load_doc(str(new.id))
    blocks = _blocks(content)
    assert [b["type"] for b in blocks] == ["heading", "taskList", "paragraph", "heading"]
    assert all(i["attrs"]["checked"] is True for i in blocks[1]["content"])
    assert _texts(content)[2] == "Written by Ana"

    history = await client.get(f"/api/v1/pages/{new.id}/history", headers=admin.headers)
    assert history.status_code == 200, history.text
    assert history.json()["versions"][0]["automation"]["name"] == "Weekly review"
