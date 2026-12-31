"""Web links to pages of the instance turned into page links in stored pages (#806)."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, XmlElement, XmlFragment, XmlText
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import Account
from tests.test_page_links import _page_doc, _paragraph, _settle, _text, _write
from trameo import cli
from trameo.api.link_rewrite import instance_origin, other_sessions, rewrite_page_links
from trameo.blocks import fragment_to_json
from trameo.comments.document import comments_doc_id
from trameo.core.config import Settings
from trameo.documents.tree import CONTENT, SYNCED, NewItem, add_items
from trameo.transfer.link_rewrite import Rewritten, rewrite_links

ONE = "0193a000-0000-7000-8000-0000000000b1"
TWO = "0193a000-0000-7000-8000-0000000000b2"
GONE = "0193a000-0000-7000-8000-0000000000b9"
HOME = "https://notes.example.org"
TITLES = {ONE: "Projet", TWO: "Été 🌞"}


def _rewrite(doc: Doc[Any], anchors: tuple[Any, ...] = ()) -> Rewritten:
    return rewrite_links(doc, CONTENT, TITLES, (HOME,), anchors)


def _content(doc: Doc[Any]) -> list[dict[str, Any]]:
    content: list[dict[str, Any]] = fragment_to_json(doc.get(CONTENT, type=XmlFragment))["content"]
    for block in content:
        for node in block.get("content", []):
            # The marks of a text come in no given order.
            if "marks" in node:
                node["marks"].sort(key=lambda mark: str(mark["type"]))
    return content


def _link(page_id: str, shown: str, **attrs: str) -> dict[str, Any]:
    return {"type": "pageLink", "attrs": {"pageId": page_id, "title": shown, **attrs}}


def test_links_become_page_links_in_place() -> None:
    doc = _page_doc(
        _paragraph(_text("intact")),
        _paragraph(
            _text("Voir 🌍 "),
            _text("Projet", f"/p/{ONE}"),
            _text(", puis "),
            _text("les vacances", f"{HOME}/p/{TWO.upper()}#dates"),
            _text(" et "),
            _text("un site", "https://example.com/a"),
            _text("."),
        ),
        {
            "type": "bulletList",
            "content": [
                {"type": "listItem", "content": [_paragraph(_text("Été 🌞", f"/p/{TWO}"))]}
            ],
        },
    )
    copy: Doc[Any] = Doc()
    copy.apply_update(doc.get_update())
    found = _rewrite(doc)
    assert (found.links, found.formatted, found.commented, found.unknown) == (3, 0, 0, 0)
    expected = [
        _paragraph(_text("intact")),
        _paragraph(
            _text("Voir 🌍 "),
            _link(ONE, "Projet"),
            _text(", puis "),
            # Its text is not the title: it stays what is shown.
            _link(TWO, "les vacances", anchor="dates", label="les vacances"),
            _text(" et "),
            _text("un site", "https://example.com/a"),
            _text("."),
        ),
        {
            "type": "bulletList",
            "content": [{"type": "listItem", "content": [_paragraph(_link(TWO, "Été 🌞"))]}],
        },
    ]
    assert _content(doc) == expected
    # The update alone brings another copy to the same content.
    assert found.update is not None
    copy.apply_update(found.update)
    assert _content(copy) == expected
    # A second time, there is nothing left to do.
    again = _rewrite(doc)
    assert (again.links, again.update) == (0, None)


def test_formatting_around_a_link_is_kept_with_its_key() -> None:
    doc = _page_doc(_paragraph(_text("x")))
    fragment = doc.get(CONTENT, type=XmlFragment)
    paragraph = fragment.children[0]
    assert isinstance(paragraph, XmlElement)
    child = paragraph.children[0]
    assert isinstance(child, XmlText)
    del child[0:1]
    child.insert(0, " fin", {"comment--a1b2": {"id": "c"}, "bold": {}})
    child.insert(0, "Projet", {"link": {"href": f"/p/{ONE}"}})
    child.insert(0, "début ", {"italic": {}})
    assert _rewrite(doc).links == 1
    before, _, after = list(paragraph.children)
    assert isinstance(before, XmlText)
    assert isinstance(after, XmlText)
    assert before.diff() == [("début ", {"italic": {}})]
    assert after.diff() == [(" fin", {"comment--a1b2": {"id": "c"}, "bold": {}})]


def test_links_left_as_they_are() -> None:
    bold = _text("Projet", f"/p/{ONE}")
    bold["marks"].append({"type": "bold"})
    doc = _page_doc(
        _paragraph(bold),
        _paragraph(_text("perdue", f"/p/{GONE}")),
        _paragraph(_text("ailleurs", f"https://example.com/p/{ONE}")),
        _paragraph(_text(f"texte /p/{ONE} et {HOME}/p/{TWO}#a.")),
    )
    content = _content(doc)
    found = _rewrite(doc)
    assert (found.links, found.update) == (0, None)
    assert (found.formatted, found.unknown) == (1, 1)
    # Addresses written as text are only reported.
    assert found.bare == [f"/p/{ONE}", f"{HOME}/p/{TWO}#a."]
    assert _content(doc) == content


@pytest.mark.parametrize("position", ["character", "end of the text"])
def test_a_commented_passage_is_not_touched(position: str) -> None:
    doc: Doc[Any] = Doc(client_id=7)
    fragment = doc.get(CONTENT, type=XmlFragment)
    for _ in range(2):
        # Clocks of each paragraph: the element, its text, then the characters.
        paragraph = fragment.children.append(XmlElement("paragraph"))
        value = paragraph.children.append(XmlText())
        value.insert(0, "Projet", {"link": {"href": f"/p/{ONE}"}})
    start = {"type": None, "tname": None, "item": {"client": 7, "clock": 3}, "assoc": 0}
    if position != "character":
        start = {"type": {"client": 7, "clock": 1}, "tname": None, "item": None, "assoc": 0}
    lost = {"type": None, "tname": None, "item": {"client": 99, "clock": 3}, "assoc": 0}
    found = _rewrite(doc, (start, lost, {"not": "a position"}, None))
    assert (found.links, found.commented) == (1, 1)
    linked = _paragraph(_text("Projet", f"/p/{ONE}"))
    assert _content(doc) == [linked, _paragraph(_link(ONE, "Projet"))]


async def _reports(app: FastAPI, page_id: UUID, *, apply: bool) -> list[Rewritten]:
    services = app.state.services
    return [
        report.found
        async for report in rewrite_page_links(services, [HOME], apply=apply)
        if report.page_id == page_id
    ]


async def test_the_pages_of_the_instance(app: FastAPI, alice: Account) -> None:
    services = app.state.services
    source, target = uuid4(), uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(source, "page", "Source"), NewItem(target, "page", "Cible")], None)
    await _write(app, alice.root_doc_id, root)
    await _write(app, str(source), _page_doc(_paragraph(_text("Cible", f"/p/{target}"))))
    await _settle(app, alice.workspace_id)

    async def stored() -> list[dict[str, Any]]:
        return _content((await services.store.load(str(source))).doc)

    before = await stored()
    # Without `apply`, the pages are only read.
    (found,) = await _reports(app, source, apply=False)
    assert found.links == 1
    assert await stored() == before
    (found,) = await _reports(app, source, apply=True)
    assert found.links == 1
    assert await stored() == [_paragraph(_link(str(target), "Cible"))]
    assert await _reports(app, source, apply=True) == []


async def test_synced_blocks_are_read(app: FastAPI, alice: Account) -> None:
    services = app.state.services
    shared, target = uuid4(), uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(target, "page", "Cible")], None)
    root.get(SYNCED, type=Map)[str(shared)] = Map({"createdAt": 1.0})
    await _write(app, alice.root_doc_id, root)
    await _write(app, str(shared), _page_doc(_paragraph(_text("Cible", f"/p/{target}"))))
    await _settle(app, alice.workspace_id)

    reports = [
        report
        async for report in rewrite_page_links(services, [HOME], apply=True)
        if report.page_id == shared
    ]
    assert [(report.title, report.found.links) for report in reports] == [("Synced block", 1)]
    doc = (await services.store.load(str(shared))).doc
    assert _content(doc) == [_paragraph(_link(str(target), "Cible"))]


async def test_comments_of_a_page_are_read(app: FastAPI, alice: Account) -> None:
    source, target = uuid4(), uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(source, "page", "Source"), NewItem(target, "page", "Cible")], None)
    await _write(app, alice.root_doc_id, root)
    page: Doc[Any] = Doc(client_id=7)
    paragraph = page.get(CONTENT, type=XmlFragment).children.append(XmlElement("paragraph"))
    paragraph.children.append(XmlText()).insert(0, "Cible", {"link": {"href": f"/p/{target}"}})
    await _write(app, str(source), page)
    comments: Doc[Any] = Doc()
    anchor = {
        "start": {"item": {"client": 7, "clock": 2}, "assoc": 0},
        "end": {"item": {"client": 7, "clock": 4}, "assoc": 0},
        "quote": "Ci",
    }
    thread, comment = str(uuid4()), str(uuid4())
    comments.get("threads", type=Map)[thread] = {
        "createdAt": 1.0,
        "createdBy": alice.user_id,
        "anchor": anchor,
    }
    comments.get("comments", type=Map)[comment] = {
        "thread": thread,
        "author": alice.user_id,
        "createdAt": 1.0,
        "body": {"type": "doc", "content": []},
    }
    await app.state.services.store.append(
        comments_doc_id(source), comments.get_update(), UUID(alice.user_id)
    )
    await _settle(app, alice.workspace_id)
    (found,) = await _reports(app, source, apply=False)
    assert (found.links, found.commented) == (0, 1)


async def test_other_sessions_are_seen(app: FastAPI, database_url: str) -> None:
    mine, other = create_async_engine(database_url), create_async_engine(database_url)
    try:
        async with other.connect() as conn:
            await conn.execute(text("SELECT 1"))
            assert await other_sessions(mine) >= 1
    finally:
        await mine.dispose()
        await other.dispose()


def test_origin_of_the_instance() -> None:
    assert instance_origin("https://Notes.example.org/app") == HOME
    assert instance_origin("") is None
    assert instance_origin(None) is None


@pytest.fixture
def command(migrated: str, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(database_url=migrated)  # type: ignore[arg-type]
    monkeypatch.setattr(cli, "get_settings", lambda: settings)


def test_command_lists_without_changing(
    app: FastAPI, command: None, capsys: pytest.CaptureFixture[str]
) -> None:
    cli.main(["rewrite-page-links"])
    out = capsys.readouterr().out
    assert "TRAMEO_PUBLIC_URL is not set" in out
    assert "Nothing was changed" in out


async def test_command_refuses_a_database_in_use(
    app: FastAPI, command: None, database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    engine = create_async_engine(database_url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            with pytest.raises(SystemExit, match="in use"):
                await asyncio.to_thread(cli.main, ["rewrite-page-links", "--yes"])
    finally:
        await engine.dispose()


def test_command_rewrites(
    app: FastAPI,
    command: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def alone(_engine: Any) -> int:
        return 0

    monkeypatch.setattr("trameo.api.link_rewrite.other_sessions", alone)
    cli.main(["rewrite-page-links", "--yes"])
    assert "Start the API again" in capsys.readouterr().out
