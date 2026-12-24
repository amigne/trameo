"""Blocks: the same conversions as the client, on the shared cases of `fixtures/blocks`."""

import json
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from pycrdt import Doc, Map, Text, XmlElement, XmlFragment, XmlText

from tests.conftest import Account
from tests.yclient import YClient
from trameo.blocks import (
    BlockModule,
    BlockRegistry,
    DuplicateBlockError,
    fragment_to_json,
    installed_modules,
    normalize,
    write_fragment,
)
from trameo.blocks.core import core_module

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "blocks"
CASES = sorted(FIXTURES.glob("*.json"))
registry = BlockRegistry(installed_modules())


def through_yjs(doc: dict[str, Any]) -> dict[str, Any]:
    """Writes the document into a Yjs fragment, encodes it, then reads it back elsewhere."""
    source: Doc[Any] = Doc()
    write_fragment(source.get("content", type=XmlFragment), doc)
    target: Doc[Any] = Doc()
    target.apply_update(source.get_update())
    return fragment_to_json(target.get("content", type=XmlFragment))


def test_cases_are_found() -> None:
    assert len(CASES) > 5


@pytest.mark.parametrize("path", CASES, ids=[p.stem for p in CASES])
def test_shared_case(path: Path) -> None:
    case = json.loads(path.read_text("utf-8"))
    missing = set(case.get("modules", [])) - {m.id for m in registry.modules}
    if missing:
        pytest.skip(f"modules absents : {missing}")
    doc = through_yjs(case["doc"])
    if "migrated" in case:
        assert registry.migrate(doc) == case["migrated"]
    assert registry.to_markdown(doc) == case["markdown"]
    assert registry.plain_text(doc) == case["text"]


def test_the_example_module_is_discovered() -> None:
    assert [m.id for m in installed_modules()] == ["core", "progress"]


def test_two_modules_cannot_declare_the_same_block() -> None:
    clone = BlockModule(id="copie", name="Copie", blocks=core_module.blocks[:1])
    with pytest.raises(DuplicateBlockError, match="is already declared by “core”"):
        BlockRegistry([core_module, clone])


def test_numbers_read_back_as_in_javascript() -> None:
    assert normalize({"level": 2.0, "ratio": 0.5, "list": [1.0, True]}) == {
        "level": 2,
        "ratio": 0.5,
        "list": [1, True],
    }


def test_malformed_attributes_do_not_break_the_export() -> None:
    doc = {
        "type": "doc",
        "content": [
            {
                "type": "heading",
                "attrs": {"level": "beaucoup"},
                "content": [{"type": "text", "text": "T"}],
            },
            {"type": "orderedList", "attrs": {"start": None}, "content": []},
            {"type": "progressBar", "attrs": {"value": "nan", "label": 3}},
        ],
    }
    assert registry.to_markdown(doc) == "# T\n\n▱▱▱▱▱▱▱▱▱▱ 0 %\n"


def test_content_written_by_y_prosemirror() -> None:
    """Exact shape produced by the client: marks in the formatting attributes."""
    doc: Doc[Any] = Doc()
    fragment = doc.get("content", type=XmlFragment)
    text = XmlText()
    fragment.children.append(XmlElement("paragraph", {}, [text]))
    text.insert(0, "a ")
    text.insert(2, "b", {"bold": {}, "comment--x1": {"id": "c"}})
    [plain, bold] = fragment_to_json(fragment)["content"][0]["content"]
    assert plain == {"type": "text", "text": "a "}
    # Yjs does not guarantee the order of formatting attributes: the converter sorts them.
    assert sorted(bold["marks"], key=lambda m: m["type"]) == [
        {"type": "bold"},
        {"type": "comment", "attrs": {"id": "c"}},
    ]
    assert registry.to_markdown(fragment_to_json(fragment)) == "a **b**\n"


def test_footnotes_and_page_titles_belong_to_each_export() -> None:
    page = "0b6c1f0e-3c4d-4e5f-8a9b-0c1d2e3f4a5b"
    doc = {
        "type": "doc",
        "content": [
            {
                "type": "paragraph",
                "content": [
                    {"type": "pageLink", "attrs": {"pageId": page, "title": "Ancien"}},
                    {"type": "footnote", "attrs": {"note": "n"}},
                ],
            }
        ],
    }
    titles = {page: "Nouveau"}
    first = registry.to_markdown(doc, titles.get)
    assert first == f"[Nouveau](/p/{page})[^1]\n\n[^1]: n\n"
    # Footnotes start again from 1, and the stored title comes back without a resolver.
    assert registry.to_markdown(doc) == f"[Ancien](/p/{page})[^1]\n\n[^1]: n\n"


# --- With the database ------------------------------------------------------


@pytest.mark.db
async def test_markdown_export_of_a_page(
    server_url: str, client: httpx.AsyncClient, alice: Account
) -> None:
    h = alice.headers
    page_id = str(uuid.uuid4())
    case = json.loads((FIXTURES / "listes.json").read_text("utf-8"))

    async with YClient(server_url, alice.root_doc_id, headers=h) as root:
        root.doc.get("pages", type=Map)[page_id] = Map(
            {"parent": None, "order": "z0", "title": Text("Liste *export*"), "trashedAt": None}
        )
        async with YClient(server_url, page_id, headers=h) as page:
            write_fragment(page.doc.get("content", type=XmlFragment), case["doc"])

            async def exported() -> httpx.Response:
                return await client.get(f"/api/v1/pages/{page_id}/markdown", headers=h)

            for _ in range(100):
                response = await exported()
                if response.status_code == 200 and "Sous-tâche" in response.text:
                    break
                await _sleep()
            assert response.headers["content-type"].startswith("text/markdown")
            assert response.text == "# Liste \\*export\\*\n\n" + case["markdown"]
            assert (
                "filename*=UTF-8''Liste%20%2Aexport%2A.md"
                in response.headers["content-disposition"]
            )
        del root.doc.get("pages", type=Map)[page_id]

    unknown = await client.get(f"/api/v1/pages/{uuid.uuid4()}/markdown", headers=h)
    assert unknown.status_code == 404
    anonymous = await client.get(f"/api/v1/pages/{page_id}/markdown")
    assert anonymous.status_code == 401


async def _sleep() -> None:
    import asyncio

    await asyncio.sleep(0.05)


@pytest.mark.db
async def test_export_follows_the_current_title_of_linked_pages(
    server_url: str, client: httpx.AsyncClient, alice: Account
) -> None:
    h = alice.headers
    source, target = str(uuid.uuid4()), str(uuid.uuid4())
    link = {"pageId": target, "title": "Ancien titre", "anchor": "suite"}
    content = {
        "type": "doc",
        "content": [{"type": "paragraph", "content": [{"type": "pageLink", "attrs": link}]}],
    }
    async with YClient(server_url, alice.root_doc_id, headers=h) as root:
        pages = root.doc.get("pages", type=Map)
        for page_id, title in ((source, "Source"), (target, "Nouveau titre")):
            pages[page_id] = Map(
                {"parent": None, "order": "z1", "title": Text(title), "trashedAt": None}
            )
        async with YClient(server_url, source, headers=h) as page:
            write_fragment(page.doc.get("content", type=XmlFragment), content)
            expected = f"# Source\n\n[Nouveau titre](/p/{target}#suite)\n"
            for _ in range(100):
                response = await client.get(f"/api/v1/pages/{source}/markdown", headers=h)
                if response.status_code == 200 and response.text == expected:
                    break
                await _sleep()
            assert response.text == expected
        del pages[source]
        del pages[target]


def test_code_keeps_no_other_mark() -> None:
    """ProseMirror refuses `code` with another mark: writing makes them compatible."""
    doc = Doc()
    fragment = doc.get("content", type=XmlFragment)
    color = {"type": "textColor", "attrs": {"color": "red"}}
    link = {"type": "link", "attrs": {"href": "https://example.org"}}
    code = {"type": "code"}
    runs = [
        {"type": "text", "text": "a", "marks": [code, color, {"type": "bold"}]},
        {"type": "text", "text": "b", "marks": [code, link]},
        {"type": "text", "text": "c", "marks": [color]},
    ]
    write_fragment(fragment, {"type": "doc", "content": [{"type": "paragraph", "content": runs}]})
    paragraph = fragment_to_json(fragment)["content"][0]["content"]
    assert [n.get("marks") for n in paragraph] == [[code], [link], [color]]


def test_link_chosen_by_an_alias_shows_it_while_the_page_keeps_it() -> None:
    page = "0b6c1f0e-3c4d-4e5f-8a9b-0c1d2e3f4a5b"
    link = {"pageId": page, "title": "Test1", "alias": "Alias1"}
    doc = {
        "type": "doc",
        "content": [{"type": "paragraph", "content": [{"type": "pageLink", "attrs": link}]}],
    }
    titles = {page: "Test1"}
    kept = registry.to_markdown(doc, titles.get, lambda _: ["alias1", "Autre"])
    assert kept == f"[Alias1](/p/{page})\n"
    # The alias was removed from the page (#4): the link shows its current title.
    assert registry.to_markdown(doc, titles.get, lambda _: []) == f"[Test1](/p/{page})\n"
    # Aliases not known: the alias is kept.
    assert registry.to_markdown(doc, titles.get) == f"[Alias1](/p/{page})\n"


def test_a_task_due_date_with_trailing_text_is_not_written() -> None:
    """#673: a due value is written only when it is a bare date; trailing text (the module
    used to accept it) is never emitted into the Markdown."""

    def task(due: str) -> dict[str, Any]:
        return {
            "type": "taskItem",
            "attrs": {"checked": False, "due": due},
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Faire"}]}],
        }

    doc = {
        "type": "doc",
        "content": [{"type": "taskList", "content": [task("2027-05-10"), task("2027-05-10](x)")]}],
    }
    md = registry.to_markdown(doc)
    assert "📅 2027-05-10" in md
    assert md.count("📅") == 1
    assert "](x)" not in md

    page = str(uuid.uuid4())
    lst = {
        "type": "pageList",
        "attrs": {
            "list": "tasks",
            "items": [
                {"id": page, "title": "P", "text": "Tâche", "due": "2027-05-10](x)"},
                {"id": page, "title": "P", "text": "Autre", "due": "2027-05-10"},
            ],
        },
    }
    md2 = registry.to_markdown({"type": "doc", "content": [lst]}, {page: "P"}.get)
    assert "📅 2027-05-10" in md2
    assert md2.count("📅") == 1
    assert "](x)" not in md2
