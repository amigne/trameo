"""HTML export of a page, a folder or a workspace (#101, ADR 0064)."""

import io
import json
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from pycrdt import Doc

from tests.conftest import Account, MakeAccount
from tests.test_import import PNG, _wait, zip_bytes
from trameo.blocks import BlockConverter, BlockModule, BlockRegistry, Node, installed_modules
from trameo.blocks.core_html import math_html
from trameo.blocks.html import safe_href
from trameo.documents import NewItem, add_items
from trameo.documents.html_export import _value, index_page
from trameo.documents.markdown_export import export_layout
from trameo.jobs.exports import WorkspaceExporter, run_export
from trameo.transfer.exports import ExportJobs

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "blocks"
registry = BlockRegistry(installed_modules())
VOID = {"br", "hr", "img", "input", "meta"}


class Page(HTMLParser):
    """Reads a page: fails on tags left open or closed twice."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.open: list[str] = []
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.words = ""
        self.feed(text)
        self.close()
        assert self.open == [], text

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))
        if tag not in VOID:
            self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert [tag] == self.open[-1:], tag
        self.open.pop()

    def handle_data(self, data: str) -> None:
        self.words += data

    def links(self) -> list[str]:
        return [str(a[k]) for _, a in self.tags for k in ("href", "src") if a.get(k)]


def _safe(page: Page) -> None:
    for tag, attrs in page.tags:
        assert tag not in {"script", "iframe", "object", "embed", "form", "base", "svg"}
        assert not [name for name in attrs if name.startswith("on")]
    for link in page.links():
        assert urlsplit(link).scheme in {"", "http", "https", "mailto", "tel"}, link


def _doc(*blocks: Node) -> Node:
    return {"type": "doc", "content": list(blocks)}


def _text(text: str, *marks: dict[str, Any]) -> Node:
    return {"type": "text", "text": text, "marks": list(marks)}


def _p(*content: Node) -> Node:
    return {"type": "paragraph", "content": list(content)}


# --- Blocks --------------------------------------------------------------------------------


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.json")), ids=lambda p: p.stem)
def test_every_block_gives_well_formed_html_without_scripts(path: Path) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))["doc"]
    _safe(Page(registry.to_html(doc)))


def test_every_core_block_and_mark_has_its_html() -> None:
    from trameo.blocks.core import core_module
    from trameo.blocks.core_html import CORE_BLOCKS, CORE_MARKS

    # Written by their parent.
    inside = {"tableRow", "tableHeader", "tableCell", "detailsSummary", "detailsContent", "tab"}
    assert {b.type for b in core_module.blocks} == set(CORE_BLOCKS) | inside
    assert {m.type for m in core_module.marks} <= set(CORE_MARKS)


def test_hostile_texts_stay_texts() -> None:
    bad = '"><script>alert(1)</script><img src=x onerror=alert(1)>'
    link = {"type": "link", "attrs": {"href": "javascript:alert(1)"}}
    quoted = {"type": "link", "attrs": {"href": f"https://e.org/{bad}"}}
    file = str(uuid4())
    doc = _doc(
        _p(_text(bad), _text("a", link), _text("b", quoted)),
        {"type": "heading", "attrs": {"level": 2, "blockId": bad}, "content": [_text(bad)]},
        {"type": "tableOfContents"},
        {"type": "codeBlock", "attrs": {"language": bad, "title": bad}, "content": [_text(bad)]},
        {"type": "callout", "attrs": {"tone": bad, "title": bad, "icon": bad}, "content": [_p()]},
        {"type": "image", "attrs": {"fileId": file, "name": bad, "alt": bad, "width": bad}},
        {"type": "file", "attrs": {"fileId": file, "name": bad}},
        {"type": "mathBlock", "attrs": {"latex": f"\\text{{{bad}}}"}},
        {"type": "importedBlock", "attrs": {"format": "html", "source": bad}},
        {"type": "column", "attrs": {"width": bad}, "content": [_p()]},
        {"type": "pageLink", "attrs": {"pageId": bad, "label": bad, "anchor": bad}},
        {"type": "footnote", "attrs": {"note": bad}},
        {"type": "mention", "attrs": {"label": bad}},
        {"type": bad, "attrs": {"x": bad}},
        {"type": "paragraph", "attrs": {"textAlign": bad}, "content": [_text(bad)]},
    )
    page = Page(registry.to_html(doc, page_href=lambda page_id, anchor: f"{page_id}#{anchor}"))
    _safe(page)
    assert "alert(1)</script>" in page.words
    assert "ab" in page.words


@pytest.mark.parametrize(
    ("href", "kept"),
    [
        ("https://e.org/a?b#c", "https://e.org/a?b#c"),
        ("mailto:a@e.org", "mailto:a@e.org"),
        (" https://e.org/My file.pdf\n", "https://e.org/My%20file.pdf"),
        ("mailto:a@e.org?subject=Hello World", "mailto:a@e.org?subject=Hello%20World"),
        ("java script:alert(1)", "java%20script:alert(1)"),
        ("../A%20b.html#x", "../A%20b.html#x"),
        ("java\nscript:alert(1)", None),
        (" JavaScript:alert(1)", None),
        ("data:text/html,x", None),
        ("file:///etc/passwd", None),
        ("//server/share", None),
        ("\\\\server\\share", None),
        ("/\\server\\share", None),
        ("/\t\\server/share", None),
        ("http://[bad", None),
        ("", None),
        (None, None),
    ],
)
def test_addresses_of_links(href: object, kept: str | None) -> None:
    assert safe_href(href) == kept


def test_a_property_is_a_link_when_it_is_an_address() -> None:
    link = '<a href="https://e.org/a">https://e.org/a</a>'
    assert _value("https://e.org/a") == link
    assert _value("https://e.org/a (old version)") == "https://e.org/a (old version)"


def test_neighbours_share_the_tags_of_a_mark() -> None:
    bold, italic = {"type": "bold"}, {"type": "italic"}
    color = {"type": "textColor", "attrs": {"color": "red"}}
    doc = _doc(_p(_text("a", bold), _text("b", italic, bold), _text("c", italic, color)))
    assert registry.to_html(doc) == (
        '<p><strong>a<em>b</em></strong><em><span class="text-red">c</span></em></p>'
    )


def test_footnotes_anchors_and_contents() -> None:
    heading = {"type": "heading", "attrs": {"level": 1}, "content": [_text("Une idée")]}
    doc = _doc(
        {"type": "tableOfContents"},
        heading,
        {**heading, "attrs": {"level": 1, "blockId": "b1"}},
        _p(_text("x"), {"type": "footnote", "attrs": {"note": "Note"}}),
    )
    page = Page(registry.to_html(doc))
    ids = [a["id"] for _, a in page.tags if a.get("id")]
    assert ids == ["une-idée", "b1", "fnref-1", "fn-1"]
    assert {link.removeprefix("#") for link in page.links()} == {"une-idée", "fn-1", "fnref-1"}


def test_formulas_become_mathml() -> None:
    out = math_html(r"\int_0^1 x^2 \, dx = \frac{1}{3}", block=True)
    assert out.startswith('<math display="block">')
    assert "<mo>∫</mo>" in out and "&amp;#x" not in out  # noqa: PT018
    assert "&lt;script&gt;" in math_html(r"\text{<script>}", block=False)
    assert "javascript" not in math_html(r"\href{javascript:alert(1)}{x}", block=False)
    assert "style=" not in math_html(r"\style{color:red}{x}", block=False)
    # What cannot be read is shown as its source.
    for source in (r"\frac{", "{" * 3000, "x" * 6000):
        assert math_html(source, block=False) == f"<code>{source}</code>"


def test_a_module_writes_its_block_or_leaves_its_text() -> None:
    def broken(_node: Node, _ctx: object) -> str:
        raise ValueError

    def text(_node: Node, _ctx: object) -> str:
        return "a < b"

    module = BlockModule(
        id="m",
        name="M",
        blocks=(
            BlockConverter("own", to_html=lambda node, ctx: f"<b>{ctx.escape('<')}</b>"),
            BlockConverter("silent", plain_text=text),
            BlockConverter("broken", plain_text=text, to_html=broken),
        ),
    )
    own = BlockRegistry([*installed_modules(), module])
    doc = _doc({"type": "own"}, {"type": "silent"}, {"type": "broken"}, {"type": "missing"})
    assert own.to_html(doc) == "<b>&lt;</b>\n<p>a &lt; b</p>\n<p>a &lt; b</p>"


# --- Files ---------------------------------------------------------------------------------


def test_layout_of_an_html_export() -> None:
    doc: Doc[Any] = Doc()
    folder, page, child, index, base, row = (uuid4() for _ in range(6))
    add_items(
        doc,
        [
            NewItem(folder, "folder", "Notes"),
            NewItem(page, "page", "Plan", parent_id=folder),
            NewItem(child, "page", "Étape", parent_id=page),
            NewItem(index, "page", "Index"),
            NewItem(base, "database", "Base"),
            NewItem(row, "page", "Ligne", parent_id=base),
        ],
        None,
    )

    def paths(**given: Any) -> list[str | None]:
        layout = export_layout(doc, extension=".html", folder_files=True, **given)
        return [item.path for item in layout.items]

    assert paths(reserved=("index",)) == [
        "Notes.html",
        "Notes/Plan.html",
        "Notes/Plan/Étape.html",
        "Index (2).html",
        "Base.html",
        "Base/Ligne.html",
    ]
    assert paths(top=page) == ["Plan.html", "Plan/Étape.html"]
    assert paths(top=page, below=False) == ["Plan.html"]
    assert paths(top=uuid4()) == []


def test_index_with_a_row_that_has_subpages() -> None:
    doc: Doc[Any] = Doc()
    folder, base, row, sub, deeper, after = (uuid4() for _ in range(6))
    add_items(
        doc,
        [
            NewItem(folder, "folder", "Folder"),
            NewItem(base, "database", "Base", parent_id=folder),
            NewItem(row, "page", "Row", parent_id=base),
            NewItem(sub, "page", "Sub", parent_id=row),
            NewItem(deeper, "page", "Deeper", parent_id=sub),
            NewItem(after, "page", "After", parent_id=folder),
        ],
        None,
    )
    layout = export_layout(doc, extension=".html", folder_files=True, reserved=("index",))
    depth, shown = 0, []
    for line in index_page(layout, "W").splitlines():
        depth += line.count("<ul>") - line.count("</ul>")
        if found := re.search(r"<li>.*?>([^<]+)</a>", line):
            shown.append((depth, found.group(1)))
    assert shown == [(1, "Folder"), (2, "Base"), (3, "Sub"), (4, "Deeper"), (2, "After")]


async def _run(client: httpx.AsyncClient, account: Account, job: Any) -> dict[str, bytes]:
    """Runs the worker job here, and downloads the archive: file → content."""
    app = client._transport.app  # type: ignore[attr-defined]
    services = app.state.services
    exporter = WorkspaceExporter(services.engine, services.files, services.blocks)
    await run_export(
        ExportJobs(services.engine),
        exporter,
        UUID(job["id"]),
        services.settings.exports_dir,
        "https://notes.example.org",
        "fr-CH",
    )
    status = await client.get(f"/api/v1/exports/{job['id']}", headers=account.headers)
    assert status.json()["status"] == "done", status.text
    archive = await client.get(f"/api/v1/exports/{job['id']}/archive", headers=account.headers)
    assert archive.status_code == 200
    with zipfile.ZipFile(io.BytesIO(archive.content)) as opened:
        return {name: opened.read(name) for name in opened.namelist()}


async def _import(client: httpx.AsyncClient, account: Account) -> tuple[str, dict[str, str]]:
    """A shared workspace: a folder with a page, its subpage and an image, and a page
    beside. The workspace, then title → id."""
    created = await client.post("/api/v1/workspaces", headers=account.headers, json={"name": "W"})
    workspace = created.json()["id"]
    files = {
        "Notes/Plan.md": (
            "---\ntags: [été]\n---\nVoir [l'étape](Plan/Étape.md#fin), [ailleurs](../Seule.md) "
            "et <b>x</b>.\n\n![Photo](photo.png)\n\n$a^2$\n"
        ),
        "Notes/Plan/Étape.md": "## Fin\n\nRetour à [Plan](../Plan.md).",
        "Notes/photo.png": PNG,
        "Seule.md": "Page seule.",
    }
    started = await client.post(
        f"/api/v1/workspaces/{workspace}/imports?source=markdown",
        headers=account.headers,
        content=zip_bytes(files),
    )
    assert (await _wait(client, account, started.json()["id"]))["status"] == "done"
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    pages = await services.documents.list_pages(UUID(workspace))
    return workspace, {page.title: str(page.id) for page in pages}


def _check_links(files: dict[str, bytes]) -> None:
    """Every link within the archive leads to a file and a place of it."""
    pages = {n: Page(b.decode()) for n, b in files.items() if n.endswith(".html")}
    for name, page in pages.items():
        _safe(page)
        for link in page.links():
            if urlsplit(link).scheme:
                continue
            target, _, anchor = link.partition("#")
            path = str((Path("/") / Path(name).parent / unquote(target)).resolve())[1:]
            path = path if target else name
            assert path in files, (name, link)
            if anchor:
                ids = {a.get("id") for _, a in pages[path].tags}
                assert unquote(anchor) in ids, (name, link)


@pytest.mark.db
async def test_export_of_a_workspace(client: httpx.AsyncClient, alice: Account) -> None:
    workspace, _ = await _import(client, alice)
    job = await client.post(
        f"/api/v1/workspaces/{workspace}/exports?format=html", headers=alice.headers
    )
    assert job.status_code == 202, job.text
    files = await _run(client, alice, job.json())
    _check_links(files)
    # The import puts what it reads in a folder of its own.
    plan_path = next(name for name in files if name.endswith("/Plan.html"))
    notes = plan_path.removesuffix("/Plan.html")
    assert {"W/index.html", f"{notes}.html", f"{notes}/Plan/Étape.html"} <= set(files)
    plan = Page(files[plan_path].decode())
    assert "Voir l'étape, ailleurs et" in plan.words
    assert "été" in plan.words
    # Its author chose no language: that of the instance.
    assert ("html", {"lang": "fr"}) in plan.tags
    assert "Sous-pages" in plan.words
    assert any(tag == "math" for tag, _ in plan.tags)
    assert any(tag == "img" for tag, _ in plan.tags)
    index = Page(files["W/index.html"].decode())
    linked = {f"W/{unquote(link)}" for link in index.links()}
    assert linked == {n for n in files if n.endswith(".html")} - {"W/index.html"}


@pytest.mark.db
async def test_export_of_a_page_by_a_reader(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    workspace, ids = await _import(client, alice)
    reader = await make_account(workspace, "viewer")
    url = f"/api/v1/pages/{ids['Plan']}/exports"
    # Not the whole workspace, which only its owners may take out.
    whole = f"/api/v1/workspaces/{workspace}/exports?format=html"
    assert (await client.post(whole, headers=reader.headers)).status_code == 403

    job = (await client.post(url, headers=reader.headers)).json()
    assert (job["page_id"], job["subpages"], job["format"]) == (ids["Plan"], True, "html")
    # The same one is given back while it waits.
    assert (await client.post(url, headers=reader.headers)).json()["id"] == job["id"]
    files = await _run(client, reader, job)
    _check_links(files)
    assert {n for n in files if n.endswith(".html")} == {"Plan/Plan.html", "Plan/Plan/Étape.html"}
    # A page left out is linked in the application.
    assert f"https://notes.example.org/p/{ids['Seule']}".encode() in files["Plan/Plan.html"]

    # Alone: its subpage is left out, and the archive before it is replaced.
    alone = (await client.post(f"{url}?subpages=false", headers=reader.headers)).json()
    assert [n for n in await _run(client, reader, alone) if n.endswith(".html")] == [
        "Plan/Plan.html"
    ]
    old = await client.get(f"/api/v1/exports/{job['id']}/archive", headers=reader.headers)
    assert old.status_code == 409
    listed = await client.get(url, headers=reader.headers)
    assert [j["status"] for j in listed.json()] == ["done", "expired"]

    # A folder; nobody else sees the export; a page in the trash or unknown has none.
    folder = f"/api/v1/pages/{ids['Notes']}/exports"
    job = (await client.post(folder, headers=reader.headers)).json()
    files = await _run(client, reader, job)
    _check_links(files)
    assert "Notes/Notes.html" in files
    hidden = await client.get(f"/api/v1/exports/{job['id']}", headers=alice.headers)
    assert hidden.status_code == 404
    stranger = await make_account()
    assert (await client.post(folder, headers=stranger.headers)).status_code == 404
    unknown = await client.post(f"/api/v1/pages/{uuid4()}/exports", headers=reader.headers)
    assert unknown.status_code == 404


@pytest.mark.db
async def test_a_person_waits_for_a_few_exports_at_a_time(
    client: httpx.AsyncClient, alice: Account
) -> None:
    _, ids = await _import(client, alice)
    answers = [
        await client.post(f"/api/v1/pages/{ids[title]}/exports", headers=alice.headers)
        for title in ("Notes", "Plan", "Étape", "Seule")
    ]
    assert [a.status_code for a in answers] == [202, 202, 202, 429]
    assert answers[-1].json()["code"] == "export_busy"
