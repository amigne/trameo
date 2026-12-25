"""Template content of database rows (#347): the cases shared with the client."""

import json
import time
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, XmlFragment

from tests.conftest import Account
from trameo.api.v1.pages import database_csv
from trameo.blocks import write_fragment
from trameo.core.planned import PlannedColumn, PlannedValue
from trameo.documents.automation_ops import TEMPLATE_DEPTH, template_chain
from trameo.documents.properties import write_database
from trameo.documents.row_template import TEMPLATE_DEPTH as ROW_TEMPLATE_DEPTH
from trameo.documents.row_template import (
    Column,
    RowVariables,
    ValueNames,
    day_text,
    expand_template_content,
    render_row_template,
    row_variables,
    template_rows,
    value_text,
)
from trameo.documents.rows import database_rows
from trameo.documents.tree import CONTENT, NewItem, add_items

CASES = json.loads(
    (Path(__file__).parents[2] / "packages/workspace/src/row-template-cases.json").read_text(
        "utf-8"
    )
)
NAMES = ValueNames(
    person=lambda i: CASES["names"]["people"].get(i, "Former member"),
    page=lambda i: CASES["names"]["pages"].get(i),
)


@pytest.mark.parametrize("case", CASES["render"], ids=lambda c: c["name"])
def test_render(case: dict[str, Any]) -> None:
    row = case["row"]
    rendered = render_row_template(
        case["template"], RowVariables(row["name"], row["date"], row["author"], row["values"])
    )
    assert rendered.content == case["content"]
    assert rendered.unknown == case["unknown"]


def test_render_long_text() -> None:
    text = "{{prop:" + " " * 80_000 + "x"
    template = {"type": "paragraph", "content": [{"type": "text", "text": text}]}
    started = time.perf_counter()
    rendered = render_row_template(template, RowVariables("", "", "", {}))
    assert time.perf_counter() - started < 5
    assert text in json.dumps(rendered.content)


@pytest.mark.parametrize("case", CASES["values"], ids=lambda c: f"{c['type']}:{c['value']}")
def test_value_text(case: dict[str, Any]) -> None:
    options = tuple((o["id"], o["name"]) for o in case["options"])
    assert value_text(case["type"], options, case["value"], NAMES) == case["text"]


@pytest.mark.parametrize("case", CASES["days"], ids=lambda c: str(c["ms"]))
def test_day_text(case: dict[str, Any]) -> None:
    assert day_text(case["ms"]) == case["text"]


def test_row_variables() -> None:
    columns = [Column("c1", "IP Address", "text"), Column("c2", "Owner", "person")]
    row = row_variables(
        " LAB01 ", 1797155280000, "u1", columns, {"c1": "10.0.0.1", "c2": ["u2"]}, NAMES
    )
    assert row == RowVariables(
        "LAB01", "2026-12-13", "Ana Silva", {"ip address": "10.0.0.1", "owner": "Bruno"}
    )


async def test_expand_fills_every_block_once() -> None:
    calls = 0
    rendered = render_row_template(
        {
            "type": "doc",
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": "{{Name}}"}]}],
        },
        RowVariables("LAB01", "", "", {}),
    )

    async def render() -> Any:
        nonlocal calls
        calls += 1
        return rendered

    page = {
        "type": "doc",
        "content": [
            {"type": "templateContent", "attrs": {"blockId": "a"}},
            {"type": "paragraph"},
            {"type": "templateContent"},
        ],
    }
    out = await expand_template_content(page, render)
    assert calls == 1
    filled = [{"type": "paragraph", "content": [{"type": "text", "text": "LAB01"}]}]
    assert out["content"][0] == {
        "type": "templateContent",
        "attrs": {"blockId": "a"},
        "content": filled,
    }
    assert out["content"][2]["content"] == filled
    # A page without the block is not rendered at all.
    assert await expand_template_content({"type": "doc", "content": []}, render) == {
        "type": "doc",
        "content": [],
    }
    assert calls == 1


async def test_expand_outside_a_row_leaves_the_block_empty() -> None:
    async def render() -> None:
        return None

    page = {"type": "doc", "content": [{"type": "templateContent"}]}
    assert await expand_template_content(page, render) == page


def test_template_chains_are_bounded() -> None:
    """#525: a long chain of templates, each shown by a database, is read quickly and
    stops at `TEMPLATE_DEPTH` templates."""
    assert ROW_TEMPLATE_DEPTH == TEMPLATE_DEPTH
    count = 300
    templates = [uuid4() for _ in range(count)]
    bases = [uuid4() for _ in range(count)]
    rows = [uuid4() for _ in range(count)]
    root: Doc[Any] = Doc()
    add_items(
        root,
        [
            *(NewItem(t, "page", f"T{n}") for n, t in enumerate(templates)),
            *(NewItem(b, "database", f"D{n}") for n, b in enumerate(bases)),
            *(
                NewItem(r, "page", f"R{n}", parent_id=b)
                for n, (r, b) in enumerate(zip(rows, bases, strict=True))
            ),
        ],
        None,
    )
    pages = root.get("pages", type=Map)
    with root.transaction():
        for n, template in enumerate(templates):
            pages[str(template)]["template"] = True
            if n:
                pages[str(template)]["templateParent"] = str(templates[n - 1])
            pages[str(bases[n])]["contentTemplate"] = str(template)
    start = time.perf_counter()
    shown = template_rows(root)
    assert time.perf_counter() - start < 20  # wide (#561): catches the blow-up only
    deepest = shown[rows[-1]].chain
    assert len(deepest) == TEMPLATE_DEPTH
    assert deepest[-1] == templates[-1]
    assert deepest[0] == templates[count - TEMPLATE_DEPTH]
    assert shown[rows[3]].chain == tuple(templates[:4])
    assert template_chain(root, templates[-1]) == list(deepest)


# --- Through the API: Markdown, print content, search ------------------------------------


def _p(text: str) -> dict[str, Any]:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


async def _routers(app: FastAPI, admin: Account) -> tuple[UUID, UUID, UUID]:
    """A database "Routeurs" naming its template, a row "LAB01" showing it."""
    services = app.state.services
    base, template, row = uuid4(), uuid4(), uuid4()
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    add_items(
        root,
        [
            NewItem(base, "database", "Routeurs"),
            NewItem(template, "page", "Configuration", parent_id=base),
            NewItem(row, "page", "LAB01", parent_id=base),
        ],
        None,
    )
    pages = root.get("pages", type=Map)
    pages[str(template)]["template"] = True
    pages[str(base)]["contentTemplate"] = str(template)
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    db: Doc[Any] = Doc()
    write_database(
        db,
        [PlannedColumn("IP Address", "text"), PlannedColumn("Site", "text")],
        [
            (
                row,
                [
                    PlannedValue("IP Address", "text", "192.168.100.10"),
                    PlannedValue("Site", "text", "Zanzibarique"),
                ],
            )
        ],
    )
    await services.hub.apply_server_update(str(base), db.get_update())
    template_doc: Doc[Any] = Doc()
    write_fragment(
        template_doc.get(CONTENT, type=XmlFragment),
        {
            "type": "doc",
            "content": [
                {
                    "type": "heading",
                    "attrs": {"level": 2},
                    "content": [{"type": "text", "text": "Base configuration for {{Name}}"}],
                },
                {
                    "type": "codeBlock",
                    "content": [
                        {
                            "type": "text",
                            "text": "hostname {{Name}}\n ip address {{prop:IP Address}}",
                        }
                    ],
                },
                _p("site {{prop:Site}} {{prop:Missing}}"),
            ],
        },
    )
    await services.hub.apply_server_update(str(template), template_doc.get_update())
    row_doc: Doc[Any] = Doc()
    write_fragment(
        row_doc.get(CONTENT, type=XmlFragment),
        {"type": "doc", "content": [_p("Before"), {"type": "templateContent"}, _p("After")]},
    )
    await services.hub.apply_server_update(str(row), row_doc.get_update())
    await services.projector.flush()
    return base, template, row


async def _settle(app: FastAPI) -> None:
    services = app.state.services
    await services.projector.flush()
    await services.indexer.flush()
    await services.indexer.catch_up()
    await services.indexer.flush()


async def _search(client: httpx.AsyncClient, account: Account, q: str) -> list[str]:
    response = await client.get(
        "/api/v1/search",
        params={"q": q, "workspace_id": account.workspace_id},
        headers=account.headers,
    )
    assert response.status_code == 200, response.text
    return [hit["title"] for hit in response.json()["hits"]]


async def test_a_row_shows_its_database_template_everywhere(
    app: FastAPI, client: httpx.AsyncClient, admin: Account
) -> None:
    services = app.state.services
    services.indexer.delay = 0.05
    base, template, row = await _routers(app, admin)

    markdown = await client.get(f"/api/v1/pages/{row}/markdown", headers=admin.headers)
    assert markdown.status_code == 200, markdown.text
    text = markdown.text
    assert "## Base configuration for LAB01" in text
    assert "hostname LAB01\n ip address 192.168.100.10" in text
    # An unknown column stays as written.
    assert "site Zanzibarique {{prop:Missing}}" in text
    assert text.index("Before") < text.index("hostname") < text.index("After")

    printed = await client.get(f"/api/v1/pages/{row}/print-content", headers=admin.headers)
    assert printed.status_code == 200, printed.text
    # Printed as its content, without the frame.
    blocks = printed.json()["content"]["content"]
    assert [b["type"] for b in blocks] == [
        "paragraph",
        "heading",
        "codeBlock",
        "paragraph",
        "paragraph",
    ]
    assert blocks[1]["content"][0]["text"] == "Base configuration for LAB01"

    # The template itself shows its variables.
    own = await client.get(f"/api/v1/pages/{template}/markdown", headers=admin.headers)
    assert "{{Name}}" in own.text

    await _settle(app)
    assert "LAB01" in await _search(client, admin, "Zanzibarique")

    # A value changes: the row is read again.
    changed = await client.patch(
        f"/api/v1/databases/{base}/rows/{row}",
        json={"values": {"Site": "Tombouctique"}},
        headers=admin.headers,
    )
    assert changed.status_code == 200, changed.text
    await _settle(app)
    assert "LAB01" in await _search(client, admin, "Tombouctique")
    assert "LAB01" not in await _search(client, admin, "Zanzibarique")

    # The template changes: its rows are read again.
    template_doc: Doc[Any] = Doc()
    template_doc.apply_update((await services.store.load(str(template))).doc.get_update())
    state = template_doc.get_state()
    fragment = template_doc.get(CONTENT, type=XmlFragment)
    with template_doc.transaction():
        write_fragment(fragment, {"type": "doc", "content": [_p("Tamanoirique {{Name}}")]})
    await services.hub.apply_server_update(str(template), template_doc.get_update(state))
    await _settle(app)
    assert "LAB01" in await _search(client, admin, "Tamanoirique")


async def test_outside_a_database_with_a_template_the_block_is_empty(
    app: FastAPI, client: httpx.AsyncClient, admin: Account
) -> None:
    services = app.state.services
    base, _, row = await _routers(app, admin)
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    del root.get("pages", type=Map)[str(base)]["contentTemplate"]
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    markdown = await client.get(f"/api/v1/pages/{row}/markdown", headers=admin.headers)
    assert markdown.status_code == 200, markdown.text
    assert "hostname" not in markdown.text
    assert "Before" in markdown.text


async def test_an_inherited_template_is_expanded_in_the_rows(
    app: FastAPI, client: httpx.AsyncClient, admin: Account
) -> None:
    """A row template inheriting from a workspace template (#432): `{{PARENT}}` takes the
    parent's content, its variables filled with the row's values too."""
    services = app.state.services
    _base, template, row = await _routers(app, admin)
    shared = uuid4()
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    add_items(root, [NewItem(shared, "page", "Procedures")], None)
    pages = root.get("pages", type=Map)
    pages[str(shared)]["template"] = True
    pages[str(template)]["templateParent"] = str(shared)
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    shared_doc: Doc[Any] = Doc()
    write_fragment(
        shared_doc.get(CONTENT, type=XmlFragment),
        {"type": "doc", "content": [_p("Procedures of {{Name}} at {{prop:Site}}")]},
    )
    await services.hub.apply_server_update(str(shared), shared_doc.get_update())
    template_doc: Doc[Any] = Doc()
    template_doc.apply_update((await services.store.load(str(template))).doc.get_update())
    state = template_doc.get_state()
    fragment = template_doc.get(CONTENT, type=XmlFragment)
    with template_doc.transaction():
        write_fragment(fragment, {"type": "doc", "content": [_p("Own part"), _p("{{PARENT}}")]})
    await services.hub.apply_server_update(str(template), template_doc.get_update(state))
    await services.projector.flush()

    markdown = await client.get(f"/api/v1/pages/{row}/markdown", headers=admin.headers)
    assert markdown.status_code == 200, markdown.text
    text = markdown.text
    assert "Procedures of LAB01 at Zanzibarique" in text
    assert "{{PARENT}}" not in text
    assert text.index("Own part") < text.index("Procedures of LAB01")


async def _write_page(app: FastAPI, page_id: UUID, paragraphs: list[str]) -> None:
    """Replaces the content of a page, as an edit would (`write_fragment` only appends)."""
    services = app.state.services
    doc: Doc[Any] = Doc()
    doc.apply_update((await services.store.load(str(page_id))).doc.get_update())
    state = doc.get_state()
    fragment = doc.get(CONTENT, type=XmlFragment)
    with doc.transaction():
        del fragment.children[0 : len(fragment.children)]
        write_fragment(fragment, {"type": "doc", "content": [_p(t) for t in paragraphs]})
    await services.hub.apply_server_update(str(page_id), doc.get_update(state))


async def test_rows_are_read_again_when_an_ancestor_template_changes(
    app: FastAPI, client: httpx.AsyncClient, admin: Account
) -> None:
    """#450: rows showing a template are read again for search when a template it inherits
    from changes, two levels up, and when the chain of templates changes."""
    services = app.state.services
    services.indexer.delay = 0.05
    _base, template, _ = await _routers(app, admin)
    middle, top = uuid4(), uuid4()
    root: Doc[Any] = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    add_items(root, [NewItem(middle, "page", "Middle"), NewItem(top, "page", "Top")], None)
    pages = root.get("pages", type=Map)
    for page_id in (middle, top):
        pages[str(page_id)]["template"] = True
    pages[str(template)]["templateParent"] = str(middle)
    pages[str(middle)]["templateParent"] = str(top)
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    await _write_page(app, top, ["Ornithorynquique"])
    await _write_page(app, middle, ["Middle part", "{{PARENT}}"])
    await _write_page(app, template, ["Own part", "{{PARENT}}"])
    await _settle(app)
    assert "LAB01" in await _search(client, admin, "Ornithorynquique")

    # The top template changes: the row shows it two levels down, and is read again.
    await _write_page(app, top, ["Pangolinique"])
    await _settle(app)
    assert "LAB01" in await _search(client, admin, "Pangolinique")
    assert "LAB01" not in await _search(client, admin, "Ornithorynquique")

    # The chain changes: the row's template no longer inherits, the row is read again.
    root = Doc()
    root.apply_update((await services.store.load(admin.root_doc_id)).doc.get_update())
    before = root.get_state()
    del root.get("pages", type=Map)[str(template)]["templateParent"]
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update(before))
    await _settle(app)
    assert "LAB01" not in await _search(client, admin, "Pangolinique")
    assert "LAB01" in await _search(client, admin, "Own")


def test_row_templates_are_not_rows() -> None:
    """Row templates of a database (#19) are not rows: the API and the CSV export skip them."""
    root: Doc[Any] = Doc()
    base, row, template = uuid4(), uuid4(), uuid4()
    add_items(
        root,
        [
            NewItem(base, "database", "Livres"),
            NewItem(row, "page", "Dune", parent_id=base),
            NewItem(template, "page", "Nouveau livre", parent_id=base, template=True),
        ],
        None,
    )
    assert [n.id for n in database_rows(root, base)] == [row]
    assert database_csv(root, Doc(), base).splitlines()[1:] == ["Dune"]
