"""Import of AFFiNE workspace backups, `.affine` files (ADR 0018).

The backups are built here, with the layout of AFFiNE 0.27's desktop "Full Backup":
real backups hold personal data and never enter the repository.
"""

import asyncio
import sqlite3
import struct
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from pycrdt import Array, Doc, Map, Text

from tests.conftest import Account
from tests.test_import import PNG, _wait, registry
from trameo.api.importer import WAITING_SECONDS
from trameo.core.planned import PlannedPerson
from trameo.documents import read_tags, read_tree
from trameo.transfer import ArchiveError, affine_backup
from trameo.transfer.affine_backup import Backup, is_backup

SPACE = "space-1"
SCHEMA = """
CREATE TABLE meta (space_id VARCHAR PRIMARY KEY NOT NULL);
CREATE TABLE snapshots (doc_id VARCHAR PRIMARY KEY NOT NULL, data BLOB NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL, updated_at TIMESTAMP NOT NULL);
CREATE TABLE updates (doc_id VARCHAR NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL, data BLOB NOT NULL,
  PRIMARY KEY (doc_id, created_at));
CREATE TABLE blobs (key VARCHAR PRIMARY KEY NOT NULL, data BLOB NOT NULL,
  mime VARCHAR NOT NULL, size INTEGER NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL, deleted_at TIMESTAMP);
"""


def block(block_id: str, flavour: str, children: list[str] | None = None, **props: Any) -> Map:
    values: dict[str, Any] = {
        "sys:id": block_id,
        "sys:flavour": flavour,
        "sys:version": 1.0,
        "sys:children": Array(children or []),
    }
    for key, value in props.items():
        values[f"prop:{key.replace('__', '.')}"] = value
    return Map(values)


def child(block_id: str, flavour: str, **props: Any) -> tuple[str, Map]:
    return block_id, block(block_id, flavour, **props)


def page_doc(title: str, *blocks: tuple[str, Map]) -> bytes:
    """A page: `affine:page` › `affine:note` › the given blocks."""
    doc = Doc()
    store = doc.get("blocks", type=Map)
    store["root"] = block("root", "affine:page", ["note"], title=Text(title))
    store["note"] = block("note", "affine:note", [i for i, _ in blocks])
    for block_id, value in blocks:
        store[block_id] = value
    return doc.get_update()


def root_doc(name: str, pages: list[dict[str, Any]], tags: dict[str, str]) -> bytes:
    doc = Doc()
    meta = doc.get("meta", type=Map)
    meta["name"] = name
    meta["pages"] = Array([Map({**p, "tags": Array(p.get("tags", []))}) for p in pages])
    options = [
        Map({"id": i, "value": v, "color": "var(--affine-tag-teal)"}) for i, v in tags.items()
    ]
    meta["properties"] = Map({"tags": Map({"options": Array(options)})})
    return doc.get_update()


def folders_doc(nodes: list[dict[str, Any]]) -> bytes:
    doc = Doc()
    for node in nodes:
        doc.get(node["id"], type=Map).update(node)
    return doc.get_update()


def write_backup(path: Path, docs: dict[str, bytes], blobs: dict[str, tuple[bytes, str]]) -> Path:
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.execute("INSERT INTO meta VALUES (?)", (SPACE,))
    for doc_id, data in docs.items():
        db.execute("INSERT INTO snapshots VALUES (?, ?, 0, 0)", (doc_id, data))
    for key, (data, mime) in blobs.items():
        db.execute("INSERT INTO blobs VALUES (?, ?, ?, ?, 0, NULL)", (key, data, mime, len(data)))
    db.commit()
    db.close()
    return path


def sample(tmp_path: Path) -> Path:
    pages = [
        {"id": "server", "title": "Serveur", "createDate": 1796079928589.0, "tags": ["t1"]},
        {"id": "install", "title": "Installation", "createDate": 1.0},
        {"id": "notes", "title": "Notes", "createDate": 2.0},
        {"id": "old", "title": "Ancien", "createDate": 3.0, "trash": True},
    ]
    server = page_doc(
        "Serveur",
        child("p1", "affine:paragraph", type="h2", text=Text("Section")),
        child("l1", "affine:list", type="numbered", order=1.0, checked=False, text=Text("un")),
        child("p2", "affine:paragraph", type="text", text=Text("voir ")),
        child("e1", "affine:embed-linked-doc", pageId="install"),
        child("e2", "affine:embed-linked-doc", pageId="old"),
        child("i1", "affine:image", sourceId="img=", width=40.0, height=24.0, caption=""),
        child("a1", "affine:attachment", sourceId="pdf=", name="r.pdf", type="application/pdf"),
        child(
            "t1",
            "affine:table",
            **{
                "rows__r1__rowId": "r1",
                "rows__r1__order": "a0",
                "columns__c1__columnId": "c1",
                "columns__c1__order": "a0",
                "columns__c2__columnId": "c2",
                "columns__c2__order": "a1",
                "cells__r1:c1__text": Text("A"),
                "cells__r1:c2__text": Text("B"),
            },
        ),
    )
    # The whiteboard: wrapped elements, and a free text block placed on the canvas.
    board = Doc()
    store = board.get("blocks", type=Map)
    store["root"] = block("root", "affine:page", ["surface", "note"], title=Text("Notes"))
    store["note"] = block("note", "affine:note", ["n1"])
    store["n1"] = block("n1", "affine:paragraph", type="text", text=Text("corps"))
    shape = Map({"type": "shape", "text": Text("Idée")})
    elements = Map({"type": "$blocksuite:internal:native$", "value": Map({"s1": shape})})
    store["surface"] = block("surface", "affine:surface", ["et"], elements=elements)
    store["et"] = block("et", "affine:edgeless-text", ["et1"])
    store["et1"] = block("et1", "affine:paragraph", type="text", text=Text("libre"))
    return write_backup(
        tmp_path / "Espace.affine",
        {
            SPACE: root_doc("Espace", pages, {"t1": "infra", "t2": "inutilisé"}),
            "db$folders": folders_doc(
                [
                    {
                        "id": "f1",
                        "type": "folder",
                        "data": "SERVICES",
                        "parentId": None,
                        "index": "a0",
                    },
                    {"id": "f2", "type": "folder", "data": "Vide", "parentId": None, "index": "Zz"},
                    {"id": "d1", "type": "doc", "data": "server", "parentId": "f1", "index": "a0"},
                    {"id": "gone", "$$DELETED": True},
                ]
            ),
            "server": server,
            "install": page_doc(
                "Installation", child("x", "affine:paragraph", type="text", text=Text("étapes"))
            ),
            "notes": board.get_update(),
            "old": page_doc("Ancien"),
        },
        {"img=": (PNG, "image/png"), "pdf=": (b"%PDF-1.4", "application/pdf")},
    )


def test_plan_from_a_backup(tmp_path: Path) -> None:
    path = sample(tmp_path)
    assert is_backup(path)
    backup = Backup(path)
    try:
        plan, title = backup.plan(None)
        assert title == "Espace"
        items = {i.title: i for i in plan.items}
        # Folders in AFFiNE's order ("Zz" sorts before "a0"), then the loose pages.
        assert [i.title for i in plan.items] == [
            "Vide",
            "SERVICES",
            "Serveur",
            "Installation",
            "Notes",
        ]
        assert items["SERVICES"].kind == "folder"
        assert items["Serveur"].parent_id == items["SERVICES"].id
        # A page in no folder goes under the first filed page that links to it.
        assert items["Installation"].parent_id == items["Serveur"].id
        assert items["Notes"].parent_id is None
        assert items["Serveur"].tags == ["infra"]
        assert items["Serveur"].created_ms == 1796079928589
        assert "Ancien" not in items
        assert any("AFFiNE trash" in w for w in plan.warnings)
        assert any("not imported (old)" in w for w in plan.warnings)

        rendered = registry.to_markdown(items["Serveur"].content or {})
        assert rendered.startswith("## Section\n\n1. un\n\nvoir")
        assert f"[Installation](/p/{items['Installation'].id})" in rendered
        assert "| A | B |" in rendered
        assert "[r.pdf](fichiers/" in rendered
        assert sorted(f.name for f in plan.files) == ["img.png", "r.pdf"]
        assert {f.name: f.read() for f in plan.files}["img.png"] == PNG

        notes = registry.to_markdown(items["Notes"].content or {})
        assert notes.startswith("corps\n\n---\n\nlibre")
        assert notes.rstrip().endswith("- Idée")
    finally:
        backup.close()


def test_pending_updates_are_applied(tmp_path: Path) -> None:
    path = sample(tmp_path)
    base = page_doc("Installation")
    doc = Doc()
    doc.apply_update(base)
    state = doc.get_state()
    store = doc.get("blocks", type=Map)
    store["x2"] = block("x2", "affine:paragraph", type="text", text=Text("ajout"))
    store["note"]["sys:children"].append("x2")
    db = sqlite3.connect(path)
    db.execute("DELETE FROM snapshots WHERE doc_id = 'install'")
    db.execute("INSERT INTO snapshots VALUES ('install', ?, 0, 0)", (base,))
    db.execute("INSERT INTO updates VALUES ('install', 1, ?)", (doc.get_update(state),))
    db.commit()
    db.close()
    backup = Backup(path)
    try:
        plan, _ = backup.plan(None)
    finally:
        backup.close()
    install = next(i for i in plan.items if i.title == "Installation")
    assert "ajout" in registry.to_markdown(install.content or {})


def test_files_over_the_limit_are_skipped(tmp_path: Path) -> None:
    backup = Backup(sample(tmp_path))
    try:
        plan, _ = backup.plan(len(PNG) - 1)
    finally:
        backup.close()
    assert [f.name for f in plan.files] == ["r.pdf"]
    assert any("File too large" in w for w in plan.warnings)


def test_other_sqlite_files_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "autre.affine"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE notes (id INTEGER)")
    db.commit()
    db.close()
    with pytest.raises(ArchiveError, match="not an AFFiNE workspace backup"):
        Backup(path)
    plain = tmp_path / "x.affine"
    plain.write_bytes(b"PK\x03\x04")
    assert not is_backup(plain)


def test_values_out_of_range_are_left_out(tmp_path: Path) -> None:
    """An infinite width or a date out of range costs the value, not the import (#922)."""
    pages = [{"id": i, "title": i, "createDate": d} for i, d in (("a", 1e300), ("b", -1e300))]
    image = child("i", "affine:image", sourceId="img=", width=float("inf"), height=24.0)
    listed = child("l", "affine:list", type="numbered", order=float("inf"), text=Text("one"))
    path = write_backup(
        tmp_path / "x.affine",
        {
            SPACE: root_doc("Space", pages, {}),
            "a": page_doc("a", image, listed),
            "b": page_doc("b"),
        },
        {"img=": (PNG, "image/png")},
    )
    backup = Backup(path)
    try:
        plan, _ = backup.plan(None)
    finally:
        backup.close()
    items = {i.title: i for i in plan.items}
    assert [items[k].created_ms for k in "ab"] == [None, None]
    content = (items["a"].content or {})["content"]
    assert [n["type"] for n in content] == ["image", "orderedList"]
    assert "naturalWidth" not in content[0]["attrs"]
    assert content[1]["attrs"]["start"] == 1


def test_a_broken_document_costs_a_warning(tmp_path: Path) -> None:
    path = sample(tmp_path)
    db = sqlite3.connect(path)
    db.execute("UPDATE snapshots SET data = ? WHERE doc_id = 'notes'", (b"\xff\x00garbage",))
    db.commit()
    db.close()
    backup = Backup(path)
    try:
        plan, _ = backup.plan(None)
    finally:
        backup.close()
    assert any("Notes: unreadable document" in w for w in plan.warnings)


@pytest.mark.db
async def test_import_of_a_backup(
    client: httpx.AsyncClient, alice: Account, tmp_path: Path
) -> None:
    data = sample(tmp_path).read_bytes()
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=affine&name=Espace.affine"
    response = await client.post(url, headers=alice.headers, content=data)
    assert response.status_code == 202, response.text
    job = await _wait(client, alice, response.json()["id"])
    assert job["status"] == "done", job
    assert job["report"]["pages"] == 3
    assert job["report"]["folders"] == 2  # SERVICES and Vide
    assert job["report"]["files"] == 2

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    root = (await services.store.load(alice.root_doc_id)).doc
    tree = {n.title: n for n in read_tree(root)}
    folder = next(n for t, n in tree.items() if t.startswith("AFFiNE import — Espace — "))
    assert tree["SERVICES"].parent_id == folder.id
    assert tree["Installation"].parent_id == tree["Serveur"].id
    assert [(t.name, t.color) for t in read_tags(root).tags] == [("infra", "green")]


# --- Databases, document properties, AI chats (ADR 0018) ----------------------------------


def _filter(column: str, function: str, *args: Any) -> dict[str, Any]:
    return {
        "type": "filter",
        "left": {"type": "ref", "name": column},
        "function": function,
        "args": [{"type": "literal", "value": a} for a in args],
    }


# Each kind of AFFiNE condition, with what Trameo keeps of it (`test_view_filters`).
KANBAN_FILTER: dict[str, Any] = {
    "type": "group",
    "op": "and",
    "conditions": [
        _filter("c1", "isNotOneOf", ["o1"]),
        _filter("c3", "greatThan", 10),
        _filter("c2", "after", 1798153200000),
        _filter("c0", "contains", "NO"),
        _filter("c6", "isEmpty"),
        _filter("c5", "startsWith", "à"),
        _filter("c9", "isNotEmpty"),
        _filter("c1", "isOneOf", []),
        _filter("c1", "isOneOf", ["o1", "o2"]),
        {
            "type": "group",
            "op": "or",
            "conditions": [_filter("c5", "is", "a"), _filter("c5", "is", "b")],
        },
        {"type": "group", "op": "or", "conditions": [_filter("c5", "isNot", "x")]},
    ],
}


def json_value(value: Any) -> Any:
    """A JSON value as BlockSuite stores it in Yjs: objects as maps, lists as arrays."""
    if isinstance(value, dict):
        return Map({k: json_value(v) for k, v in value.items()})
    if isinstance(value, list):
        return Array([json_value(v) for v in value])
    if isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    return value


def rich_sample(tmp_path: Path, owners: tuple[str, ...] = ("user-1",)) -> Path:
    """A page with a database (kanban and calendar views), document properties and an AI
    chat, with the layout of AFFiNE 0.27."""
    pages = [
        {"id": "plan", "title": "Plan", "createDate": 1.0},
        {"id": "noel", "title": "NOEL", "createDate": 2.0},
        {"id": "model", "title": "Modèle", "createDate": 3.0},
    ]
    doc = Doc()
    store = doc.get("blocks", type=Map)
    store["root"] = block("root", "affine:page", ["note"], title=Text("Plan"))
    store["note"] = block("note", "affine:note", ["db", "chat"])
    reference = {"reference": {"type": "LinkedPage", "pageId": "noel"}}
    noel_title = Text()
    store["r1"] = block("r1", "affine:paragraph", ["r1c"], type="text", text=noel_title)
    noel_title.insert(0, " ", reference)
    store["r1c"] = block("r1c", "affine:paragraph", type="text", text=Text("détail"))
    store["r2"] = block("r2", "affine:paragraph", type="text", text=Text("Courses"))
    store["r2"]["prop:meta:createdAt"] = 1796079928589.0
    options = Array(
        [
            Map({"id": "o1", "value": "Todo", "color": "var(--affine-v2-chip-label-white)"}),
            Map({"id": "o2", "value": "Done", "color": "var(--affine-v2-chip-label-teal)"}),
        ]
    )
    columns = Array(
        [
            Map({"id": "c0", "name": "Title", "type": "title", "data": Map()}),
            Map(
                {"id": "c1", "name": "Status", "type": "select", "data": Map({"options": options})}
            ),
            Map({"id": "c2", "name": "Date", "type": "date", "data": Map()}),
            Map({"id": "c3", "name": "Avancement", "type": "progress", "data": Map()}),
            Map({"id": "c4", "name": "Owner", "type": "member", "data": Map()}),
            Map({"id": "c5", "name": "Note", "type": "rich-text", "data": Map()}),
            Map({"id": "c6", "name": "Créé", "type": "created-time", "data": Map()}),
        ]
    )
    cells = Map(
        {
            "r1": Map(
                {
                    "c1": Map({"columnId": "c1", "value": "o2"}),
                    # Local midnight in Paris: 25 December 2026.
                    "c2": Map({"columnId": "c2", "value": 1798153200000.0}),
                    "c3": Map({"columnId": "c3", "value": 40.0}),
                    "c4": Map({"columnId": "c4", "value": Array(list(owners))}),
                    "c5": Map({"columnId": "c5", "value": Text("à voir")}),
                }
            ),
        }
    )
    views = Array(
        [
            Map(
                {
                    "id": "v1",
                    "name": "Kanban View",
                    "mode": "kanban",
                    "groupBy": Map({"columnId": "c1", "type": "groupBy"}),
                    "columns": Array([Map({"id": "c3", "hide": True})]),
                    "filter": json_value(KANBAN_FILTER),
                    "sort": json_value(
                        {
                            "sortBy": [
                                {"ref": {"type": "ref", "name": "c2"}, "desc": True},
                                {"ref": {"type": "ref", "name": "c0"}, "desc": False},
                                {"ref": {"type": "ref", "name": "c9"}, "desc": False},
                            ],
                            "manuallySort": [],
                        }
                    ),
                }
            ),
            Map(
                {
                    "id": "v2",
                    "name": "Calendar View",
                    "mode": "calendar",
                    "date": Map({"startColumnId": "c2"}),
                    "filter": Map({"type": "group", "op": "and", "conditions": Array()}),
                }
            ),
        ]
    )
    store["db"] = block(
        "db",
        "affine:database",
        ["r1", "r2"],
        title=Text("Suivi"),
        columns=columns,
        cells=cells,
        views=views,
    )
    messages = (
        '[{"role": "user", "content": "Résume", "userName": "yann",'
        ' "createdAt": "2026-11-29T12:52:23.745Z"},'
        ' {"role": "assistant", "content": "**Fait** :\\n\\n- un", "createdAt": "x"}]'
    )
    store["chat"] = block("chat", "affine:embed-ai-chat", messages=messages)

    properties = Doc()
    properties.get("plan", type=Map).update(
        {
            "id": "plan",
            "pageWidth": "fullWidth",
            "journal": "2026-12-01",
            "custom:p1": "42",
            "custom:p2": "true",
            "custom:p3": "",
            "custom:p4": "2026-12-02",
            "custom:p5": "old",
        }
    )
    properties.get("model", type=Map).update({"id": "model", "isTemplate": True})
    definitions = Doc()
    for key, name, kind, extra in [
        ("p1", "Budget", "number", {}),
        ("p2", "Validé", "checkbox", {}),
        ("p3", "Remarque", "text", {}),
        ("p4", "Échéance", "date", {}),
        ("p5", "Ancienne", "text", {"isDeleted": True}),
    ]:
        definitions.get(key, type=Map).update({"id": key, "name": name, "type": kind, **extra})
    return write_backup(
        tmp_path / "Riche.affine",
        {
            SPACE: root_doc("Riche", pages, {}),
            "plan": doc.get_update(),
            "noel": page_doc("NOEL"),
            "model": page_doc("Modèle"),
            "db$docProperties": properties.get_update(),
            "db$docCustomPropertyInfo": definitions.get_update(),
        },
        {},
    )


def test_databases_properties_and_chats(tmp_path: Path) -> None:
    backup = Backup(rich_sample(tmp_path))
    try:
        plan, _ = backup.plan(None)
    finally:
        backup.close()
    items = {i.title: i for i in plan.items if i.kind != "page" or i.parent_id is None}
    page, database = items["Plan"], items["Suivi"]
    assert database.kind == "database"
    assert database.parent_id == page.id
    content = page.content or {}
    assert content["content"][0] == {
        "type": "databaseView",
        "attrs": {"databaseId": str(database.id)},
    }
    columns = {c.name: c for c in database.columns}
    assert list(columns) == ["Status", "Date", "Avancement", "Owner", "Note", "Créé"]
    assert columns["Owner"].type == "person"
    assert columns["Status"].options == (("Todo", "gray"), ("Done", "green"))
    assert columns["Avancement"].number_format == "percent"
    kanban, calendar = database.views
    assert (kanban.type, kanban.group, kanban.hidden) == ("board", "Status", ("Avancement",))
    assert (calendar.type, calendar.date) == ("calendar", "Date")
    assert kanban.sorts == (("Date", "desc"), ("title", "asc"))
    assert (calendar.sorts, calendar.filters) == ((), ())

    rows = [i for i in plan.items if i.parent_id == database.id]
    assert [r.title for r in rows] == ["NOEL", "Courses"]
    values = {v.name: v.value for v in rows[0].properties}
    assert values == {
        "Status": "Done",
        "Date": {"start": "2026-12-25"},
        "Avancement": 0.4,
        "Owner": [PlannedPerson(source_id="AFFiNE user-1")],
        "Note": "à voir",
    }
    noel = next(i for i in plan.items if i.title == "NOEL" and i.parent_id is None)
    row_page = registry.to_markdown(rows[0].content or {})
    assert row_page.startswith(f"[NOEL](/p/{noel.id})\n\ndétail")
    assert {v.name: v.value for v in rows[1].properties} == {"Créé": {"start": "2026-12-01"}}
    assert rows[1].created_ms == 1796079928589

    assert page.width == "full"
    assert {v.name: (v.type, v.value) for v in page.properties} == {
        "Journal": ("date", {"start": "2026-12-01"}),
        "Budget": ("number", 42),
        "Validé": ("checkbox", True),
        "Remarque": ("text", None),
        "Échéance": ("date", {"start": "2026-12-02"}),
    }
    assert items["Modèle"].template is True

    rendered = registry.to_markdown(content)
    assert "> **AI chat**" in rendered
    assert "> **yann — 2026-11-29 12:52**\n>\n> Résume" in rendered
    assert "> **Fait** :\n>\n> - un" in rendered


def test_view_filters(tmp_path: Path) -> None:
    """What can be said with Trameo's filters (all must match) is kept; the rest is left
    out with a warning, so the view shows more rows than in AFFiNE, never fewer."""
    backup = Backup(rich_sample(tmp_path))
    try:
        plan, _ = backup.plan(None)
    finally:
        backup.close()
    database = next(i for i in plan.items if i.kind == "database")
    assert [(f.column, f.op, f.value) for f in database.views[0].filters] == [
        ("Status", "isNot", "Todo"),
        ("Avancement", "gt", 0.1),
        ("Date", "after", "2026-12-25"),
        ("title", "contains", "NO"),
        ("Créé", "empty", None),
        ("Note", "isNot", "x"),
    ]
    prefix = "Plan: View “Kanban View”: "
    warnings = [w.removeprefix(prefix) for w in plan.warnings if w.startswith(prefix)]
    assert warnings == [
        "Filter “Note starts with” not kept",
        "Filter on a column not kept, ignored",
        "Filter “Status is one of” not kept (several values)",
        "“Or” filter not kept (Trameo combines filters with “and”)",
    ]


@pytest.mark.db
async def test_import_of_a_database(
    client: httpx.AsyncClient, alice: Account, tmp_path: Path
) -> None:
    data = rich_sample(tmp_path).read_bytes()
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=affine&name=Riche.affine"
    response = await client.post(url, headers=alice.headers, content=data)
    assert response.status_code == 202, response.text
    job = await _wait(client, alice, response.json()["id"])
    # AFFiNE gives only its own user ids: the import asks who each account is (#26), the
    # account importing proposed for a lone one.
    assert job["status"] == "waiting", job
    assert job["report"]["people"] == [
        {
            "key": "AFFiNE user-1",
            "label": "AFFiNE user-1",
            "email": None,
            "count": 1,
            "columns": ["Owner"],
            "suggested": alice.user_id,
        }
    ]
    answered = await client.post(
        f"/api/v1/imports/{job['id']}/people",
        headers=alice.headers,
        json={"people": [{"key": "AFFiNE user-1", "member_id": alice.user_id}]},
    )
    assert answered.status_code == 200, answered.text
    job = await _wait(client, alice, job["id"])
    assert job["status"] == "done", job
    assert job["report"]["databases"] == 1

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    root = (await services.store.load(alice.root_doc_id)).doc
    tree = {n.title: n for n in read_tree(root)}
    entry = root.get("pages", type=Map)[str(tree["Plan"].id)]
    assert entry["width"] == "full"
    assert root.get("pages", type=Map)[str(tree["Modèle"].id)]["template"] is True
    database = (await services.store.load(str(tree["Suivi"].id))).doc
    properties = {str(p["name"]): key for key, p in database.get("properties", type=Map).items()}
    views = sorted(
        (dict(v) for v in database.get("views", type=Map).values()), key=lambda v: v["order"]
    )
    assert [(v["name"], v["type"]) for v in views] == [
        ("Kanban View", "board"),
        ("Calendar View", "calendar"),
    ]
    assert views[0]["group"] == properties["Status"]
    assert views[0]["hidden"] == [properties["Avancement"]]
    assert views[1]["date"] == properties["Date"]
    status = database.get("properties", type=Map)[properties["Status"]]
    todo = next(key for key, o in status["options"].items() if o["name"] == "Todo")
    assert views[0]["sorts"] == [
        {"property": properties["Date"], "direction": "desc"},
        {"property": "title", "direction": "asc"},
    ]
    assert views[0]["filters"] == [
        {"property": properties["Status"], "op": "isNot", "value": todo},
        {"property": properties["Avancement"], "op": "gt", "value": 0.1},
        {"property": properties["Date"], "op": "after", "value": "2026-12-25"},
        {"property": "title", "op": "contains", "value": "NO"},
        {"property": properties["Créé"], "op": "empty"},
        {"property": properties["Note"], "op": "isNot", "value": "x"},
    ]
    rows = database.get("pages", type=Map)
    noel_row = next(
        n for n in read_tree(root) if n.title == "NOEL" and n.parent_id == tree["Suivi"].id
    )
    assert rows[str(noel_row.id)][f"prop:{properties['Date']}"] == {"start": "2026-12-25"}
    assert rows[str(noel_row.id)][f"prop:{properties['Owner']}"] == [str(alice.user_id)]


@pytest.mark.db
async def test_people_of_a_backup_mapped_by_hand(
    client: httpx.AsyncClient, admin: Account, make_account: Any, tmp_path: Path
) -> None:
    """Two AFFiNE accounts (#26): the import waits; one is given to a member, the other
    left out; a waiting import can also be cancelled, and expires."""
    shared = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Duo"})
    alice = Account(
        admin.token, admin.user_id, admin.email, shared.json()["id"], shared.json()["root_doc_id"]
    )
    bob = await make_account(alice.workspace_id, "editor")
    data = rich_sample(tmp_path, ("user-1", "user-2")).read_bytes()
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=affine&name=Deux.affine"
    job = await _wait(
        client, alice, (await client.post(url, headers=alice.headers, content=data)).json()["id"]
    )
    assert job["status"] == "waiting", job
    assert [(p["key"], p["suggested"]) for p in job["report"]["people"]] == [
        ("AFFiNE user-1", None),
        ("AFFiNE user-2", None),
    ]
    # The people questions hold names from the source: only the starter sees them (#679).
    status_id = f"/api/v1/imports/{job['id']}"
    assert "people" not in (await client.get(status_id, headers=bob.headers)).json()["report"]
    assert (await client.get(status_id, headers=alice.headers)).json()["report"]["people"]
    people = f"/api/v1/imports/{job['id']}/people"
    # Only the account that started it answers; with people and members of the import.
    assert (await client.post(people, headers=bob.headers, json={"people": []})).status_code == 404
    unknown = {"people": [{"key": "AFFiNE user-9", "member_id": None}]}
    assert (await client.post(people, headers=alice.headers, json=unknown)).status_code == 422
    stranger = {"people": [{"key": "AFFiNE user-1", "member_id": str(uuid4())}]}
    assert (await client.post(people, headers=alice.headers, json=stranger)).status_code == 422
    answer = {
        "people": [
            {"key": "AFFiNE user-1", "member_id": bob.user_id},
            {"key": "AFFiNE user-2", "member_id": None},
        ]
    }
    assert (await client.post(people, headers=alice.headers, json=answer)).status_code == 200
    job = await _wait(client, alice, job["id"])
    assert job["status"] == "done", job
    assert (
        "Property “Owner”: people missing from the workspace, not kept: AFFiNE user-2"
        in job["report"]["warnings"]
    )
    assert (await client.post(people, headers=alice.headers, json=answer)).status_code == 409
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    root = (await services.store.load(alice.root_doc_id)).doc
    tree = {n.title: n for n in read_tree(root)}
    database = (await services.store.load(str(tree["Suivi"].id))).doc
    properties = {str(p["name"]): key for key, p in database.get("properties", type=Map).items()}
    owners = [
        row.get(f"prop:{properties['Owner']}")
        for row in database.get("pages", type=Map).values()
        if row.get(f"prop:{properties['Owner']}") is not None
    ]
    assert owners == [[bob.user_id]]

    # Cancelled: nothing written.
    second = await _wait(
        client, alice, (await client.post(url, headers=alice.headers, content=data)).json()["id"]
    )
    cancelled = await client.post(f"/api/v1/imports/{second['id']}/cancel", headers=alice.headers)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["finished_at"] is not None

    # Unanswered for a day: dropped.
    third = await _wait(
        client, alice, (await client.post(url, headers=alice.headers, content=data)).json()["id"]
    )
    await services.importer.expire(time.monotonic() + WAITING_SECONDS + 1)
    expired = (await client.get(f"/api/v1/imports/{third['id']}", headers=alice.headers)).json()
    assert (expired["status"], expired["error_code"]) == ("interrupted", "import_expired")


async def test_too_many_waiting_imports_are_refused(
    client: httpx.AsyncClient, admin: Account, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#678: past the bound on imports waiting for answers, a new one fails instead of
    holding another archive in memory."""
    from trameo.api import importer

    monkeypatch.setattr(importer, "MAX_WAITING", 0)
    shared = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Plein"})
    alice = Account(
        admin.token, admin.user_id, admin.email, shared.json()["id"], shared.json()["root_doc_id"]
    )
    data = rich_sample(tmp_path, ("user-1", "user-2")).read_bytes()
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=affine&name=Plein.affine"
    job = await _wait(
        client, alice, (await client.post(url, headers=alice.headers, content=data)).json()["id"]
    )
    assert (job["status"], job["error_code"]) == ("failed", "import_too_many_waiting"), job


async def test_an_import_that_takes_too_long_is_stopped(
    client: httpx.AsyncClient,
    alice: Account,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from trameo.api import importer

    services = client._transport.app.state.services  # type: ignore[attr-defined]

    async def forever(*args: Any) -> None:
        await asyncio.sleep(60)

    monkeypatch.setattr(importer, "MAX_SECONDS", 0.2)
    monkeypatch.setattr(services.importer, "_run", forever)
    data = rich_sample(tmp_path, ("user-1", "user-2")).read_bytes()
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=affine&name=Long.affine"
    job = await _wait(
        client, alice, (await client.post(url, headers=alice.headers, content=data)).json()["id"]
    )
    assert (job["status"], job["error_code"]) == ("failed", "import_too_long"), job


def test_a_backup_that_repeats_its_content_is_refused(tmp_path: Path) -> None:
    """Pages of the file that lead to the same one, again and again: SQLite would give far
    more rows than the file holds."""
    page = 65536
    path = tmp_path / "loop.affine"
    db = sqlite3.connect(path)
    db.execute(f"PRAGMA page_size = {page}")
    db.execute("CREATE TABLE meta (space_id TEXT)")
    db.execute("INSERT INTO meta VALUES ('w')")
    db.execute("CREATE TABLE blobs (key TEXT, data BLOB, mime TEXT, size INT, deleted_at INT)")
    db.execute("CREATE TABLE snapshots (doc_id TEXT, data BLOB)")
    db.executemany("INSERT INTO snapshots VALUES ('w', ?)", [(b"\0\0",)] * 20_000)
    db.commit()
    root = db.execute("SELECT rootpage FROM sqlite_master WHERE name = 'snapshots'").fetchone()[0]
    db.close()
    raw = bytearray(path.read_bytes())
    top = raw[(root - 1) * page : root * page]
    assert top[0] == 5
    first = struct.unpack(">H", top[12:14])[0]
    leaf = struct.unpack(">I", top[first : first + 4])[0]
    again, start = bytearray(page), page - 5 * 9000
    again[0:12] = struct.pack(">BHHHBI", 5, 0, 9000, start, 0, leaf)
    for i in range(9000):
        at = start + 5 * i
        again[at : at + 5] = struct.pack(">IB", leaf, 1)
        again[12 + 2 * i : 14 + 2 * i] = struct.pack(">H", at)
    raw[(root - 1) * page : root * page] = again
    path.write_bytes(raw)
    backup = Backup(path)
    try:
        with pytest.raises(ArchiveError):
            backup.plan(None)
    finally:
        backup.close()


def test_a_query_that_does_not_end_is_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backup = Backup(sample(tmp_path))
    monkeypatch.setattr(affine_backup, "_MAX_SQL_SECONDS", 0.2)
    try:
        with pytest.raises(ArchiveError):
            backup._rows(
                "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) "
                "SELECT i FROM n WHERE i < 0"
            )
    finally:
        backup.close()


def test_documents_that_all_share_one_content_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backup = Backup(sample(tmp_path))
    try:
        assert backup.doc("server") is not None
        monkeypatch.setattr(backup, "_docs_left", 10)
        with pytest.raises(ArchiveError):
            backup.doc("server")
    finally:
        backup.close()
