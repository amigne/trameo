"""Import of archives from other systems (ADR 0010)."""

import asyncio
import io
import json
import tarfile
import time
import uuid
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, XmlFragment

from tests.conftest import Account
from trameo.api.v1.pages import front_matter
from trameo.blocks import BlockRegistry, fragment_to_json, installed_modules
from trameo.core.planned import PlannedValue
from trameo.documents import NewItem, add_items, read_tags, read_tree
from trameo.documents.properties import Losses, page_values, read_properties, write_database
from trameo.transfer import Archive, ArchiveError, build_plan
from trameo.transfer.archive import MAX_TAR_HEADER
from trameo.transfer.markdown_in import (
    MAX_FRONT_MATTER,
    MAX_NESTING,
    FileTarget,
    Options,
    PageTarget,
    anchor_of,
    convert,
    split_front_matter,
)
from trameo.transfer.sources import MAX_NOTE_TAGS, _tags

registry = BlockRegistry(installed_modules())
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00"
    b"\x00\x00IEND\xaeB`\x82"
)


def zip_bytes(files: dict[str, bytes | str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data.encode() if isinstance(data, str) else data)
    return buffer.getvalue()


def archive_of(tmp_path: Path, data: bytes, name: str = "a.zip") -> Archive:
    path = tmp_path / name
    path.write_bytes(data)
    return Archive(path)


class Links:
    def __init__(self, pages: dict[str, str] | None = None, files: set[str] | None = None) -> None:
        self.pages = pages or {}
        self.files = files or set()

    def page(self, target: str) -> PageTarget | None:
        title = self.pages.get(target)
        return PageTarget(uuid.UUID(int=len(title)), title) if title else None

    def page_by_id(self, page_id: str) -> PageTarget | None:
        return None

    def file(self, target: str) -> FileTarget | None:
        if target not in self.files:
            return None
        return FileTarget(uuid.UUID(int=99), target, "image/png", 3)


class Instance:
    """A resolver that knows a few pages of this instance by id (#782)."""

    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages  # id -> title

    def page(self, target: str) -> PageTarget | None:
        return None

    def page_by_id(self, page_id: str) -> PageTarget | None:
        title = self.pages.get(page_id)
        return PageTarget(uuid.UUID(page_id), title) if title else None

    def file(self, target: str) -> FileTarget | None:
        return None


def md(text: str, *, obsidian: bool = True, links: Links | None = None) -> str:
    out = convert(
        text,
        links or Links(),
        Options("Obsidian", soft_break="break" if obsidian else "space", obsidian=obsidian),
    )
    return registry.to_markdown(out.doc)


# --- Conversion ------------------------------------------------------------------------


def test_anchors_like_the_client() -> None:
    assert anchor_of("Installer Trameo") == "installer-trameo"
    assert anchor_of("  Étape 2 : l'import ! ") == "étape-2--limport-"


def test_yaml_front_matter() -> None:
    front, raw, body = split_front_matter("---\ntitle: T\ntags: [a, b]\n---\nCorps\n")
    assert front == {"title": "T", "tags": ["a", "b"]}
    assert raw == "title: T\ntags: [a, b]"
    assert body == "Corps\n"
    assert split_front_matter("---\n: [\n---\nx")[0] is None
    assert split_front_matter("Pas d'en-tête")[1] is None


def test_round_trip_of_core_blocks() -> None:
    """Markdown exported by Trameo is imported back identically."""
    source = (
        "## Titre\n\nUn **gras** *italique* ~~barré~~ `code` <mark>fluo</mark> "
        "x<sup>2</sup> H<sub>2</sub>O <u>souligné</u> [lien](https://exemple.org)\n\n"
        "- un\n  - un.un\n- deux\n\n3. trois\n4. quatre\n\n"
        "- [ ] à faire\n- [x] fait\n- [/] en cours 📅 2026-12-01\n- [-] annulée\n\n"
        "> [!WARNING]- Prudence\n> Contenu\n\n> Citation\n\n"
        '```python title="a.py"\nprint(1)\n```\n\n'
        "| A | B |\n| --- | --- |\n| 1 | 2 |\n\n"
        "$$\na+b\n$$\n\nAvec $x^2$ et une note[^1].\n\n---\n\n"
        "<details>\n<summary>Plus</summary>\n\nDedans\n\n</details>\n\n[^1]: La note\n"
    )
    assert md(source, obsidian=False) == source


@pytest.mark.parametrize(
    "source",
    [
        "<details>\n" + "<summary>" * 20_000 + "\n</details>\n",
        "<details>\n" + "<summary" * 20_000 + "\n</details>\n",
        "<details>\n\nx\n\n" * 10_000,
        "<aside>\n\nx\n\n" * 10_000,
        "<details>\n\n" * 5_000 + "</details>\n\n" * 5_000,
        "<details>\n" * 5_000 + "</details>\n" * 5_000,
    ],
    ids=["summaries", "open summaries", "details", "asides", "nested details", "nested in a block"],
)
def test_long_html_elements(source: str) -> None:
    started = time.perf_counter()
    convert(source, Links(), Options("api"))
    assert time.perf_counter() - started < 10


def test_html_elements_inside_one_another() -> None:
    """Up to `MAX_NESTING` levels are converted; the source of the others is kept."""

    def nested(levels: int) -> str:
        return "<details>\n\n" * levels + "Au fond\n\n" + "</details>\n\n" * levels

    assert convert(nested(MAX_NESTING), Links(), Options("api")).imported_blocks == 0
    deeper = convert(nested(MAX_NESTING + 1), Links(), Options("api"))
    assert deeper.imported_blocks == 2
    assert "Au fond" in json.dumps(deeper.doc)


INSTANCE = "https://notes.example.org"


def _inline(out: Any) -> list[dict[str, Any]]:
    return out.doc["content"][0]["content"]


def _instance(text: str, resolver: Instance) -> Any:
    return convert(text, resolver, Options("api", page_url_bases=(INSTANCE,)))


def test_instance_page_links_both_forms() -> None:
    """`[x](/p/<id>)` and `[x](<instance>/p/<id>)` become page links, with the anchor and
    the label kept; another site's `/p/<id>` stays a web link (#782)."""
    known = "11111111-1111-1111-1111-111111111111"
    out = _instance(
        f"[rel](/p/{known}) and [abs]({INSTANCE}/p/{known}#section) and "
        f"[outside](https://other.example/p/{known})",
        Instance({known: "Target"}),
    )
    inline = _inline(out)
    links = [n for n in inline if n["type"] == "pageLink"]
    assert [n["attrs"]["pageId"] for n in links] == [known, known]
    assert links[0]["attrs"].get("label") == "rel"
    assert links[1]["attrs"].get("label") == "abs"
    assert links[1]["attrs"].get("anchor") == "section"
    # The other site is left as a web link, never turned into a page link.
    web = [n for n in inline if n["type"] == "text" and n.get("marks")]
    assert any(
        n["text"] == "outside"
        and any(m["type"] == "link" and "other.example" in m["attrs"]["href"] for m in n["marks"])
        for n in web
    )
    assert not out.warnings


def test_instance_link_that_cannot_be_resolved_is_kept_and_reported() -> None:
    """A link to a page that is unknown or that the writer may not read stays a web link and
    is reported, never dropped; its title is never looked up (#715, #782)."""
    missing = "22222222-2222-2222-2222-222222222222"
    out = _instance(f"see [here](/p/{missing})", Instance({}))
    inline = _inline(out)
    assert not [n for n in inline if n["type"] == "pageLink"]
    kept = [n for n in inline if n["type"] == "text" and n["text"] == "here"]
    assert kept
    assert any(
        m["type"] == "link" and m["attrs"]["href"] == f"/p/{missing}" for m in kept[0]["marks"]
    )
    assert out.warnings
    assert missing in out.warnings[0]


def test_obsidian_syntax() -> None:
    links = Links({"Autre": "Autre", "Dossier/Note": "Note"}, {"img.png"})
    out = md(
        "Voir [[Autre]], [[Autre#Mon Titre|là]], [[Dossier/Note]], [[Absente]].\n"
        "Retour ==fluo==\n\n![[img.png]]\n\n- [?] question",
        links=links,
    )
    assert "[Autre](/p/00000000-0000-0000-0000-000000000005)" in out
    assert "[là](/p/00000000-0000-0000-0000-000000000005#mon-titre)" in out
    assert "\\[\\[Absente\\]\\]" in out
    assert ".\\\nRetour <mark>fluo</mark>" in out
    assert "![](fichiers/00000000-img.png)" in out
    assert "- [?] question" in out


def test_obsidian_block_ids_and_transclusions() -> None:
    """#37: `^id` becomes the block's identifier; a transclusion or a link to `#^id`
    becomes a link to that block, and to the page or its heading otherwise."""
    links = Links({"Autre": "Autre"})
    out = convert(
        "Un paragraphe cité ^cite-1\n\n"
        "- premier\n- second ^item2\n\n"
        "| A |\n| --- |\n| 1 |\n\n^table\n\n"
        "![[Autre#^cite-1]]\n\n![[Autre]]\n\n![[Autre#Section]]\n\n[[Autre#^bad id]]\n",
        links,
        Options("Obsidian", soft_break="break", obsidian=True),
    )
    content = out.doc["content"]
    assert content[0]["attrs"]["blockId"] == "cite-1"
    assert content[0]["content"] == [{"type": "text", "text": "Un paragraphe cité"}]
    second = content[1]["content"][1]["content"][0]
    assert second["attrs"]["blockId"] == "item2"
    assert second["content"][-1]["text"] == "second"
    assert content[2]["type"] == "table"
    assert content[2]["attrs"]["blockId"] == "table"
    links_out = [n["content"][0] for n in content[3:7]]
    assert [link["type"] for link in links_out] == ["pageLink"] * 4
    assert links_out[0]["attrs"]["anchor"] == "cite-1"
    assert "anchor" not in links_out[1]["attrs"]
    assert links_out[2]["attrs"]["anchor"] == "section"
    assert "anchor" not in links_out[3]["attrs"]
    assert out.warnings == []


def test_what_is_not_recognized_is_kept() -> None:
    result = convert(
        '<video src="v.mp4"></video>\n\nTexte <kbd>Ctrl</kbd> <abbr title="x">y</abbr>\n\n'
        "![distante](https://exemple.org/a.png)\n\n<aside>\n💡 Astuce\n\n</aside>\n",
        Links(),
        Options("Notion"),
    )
    kinds = [n["type"] for n in result.doc["content"]]
    assert kinds == ["importedBlock", "paragraph", "importedBlock", "callout"]
    assert result.doc["content"][0]["attrs"]["source"] == '<video src="v.mp4"></video>'
    assert result.doc["content"][3]["attrs"] == {"tone": "info", "icon": "💡"}
    text = json.dumps(result.doc["content"][1], ensure_ascii=False)
    assert "Ctrl" in text
    assert '<abbr title=\\"x\\">' in text
    assert result.imported_blocks == 2


# --- Archives --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("written", "read"),
    [
        *((text, text) for text in ("12:30", "1:30:00", "01234", "-007", "1_000", "0x1F")),
        *((text, text) for text in ("NO", "no", "yes", "On", "off", "y", "01.02", "1e5", "=")),
        ("true", True),
        ("False", False),
        ("0", 0),
        ("-12", -12),
        ("3.50", 3.5),
        (".5", 0.5),
        ("1.5e3", 1500.0),
        ("~", None),
        ("", None),
        ("'12'", "12"),
        ("2026-01-02", date(2026, 1, 2)),
        ("2026-01-02 10:30:00", datetime(2026, 1, 2, 10, 30)),
        ("2026-01-02T10:30:00Z", datetime(2026, 1, 2, 10, 30, tzinfo=UTC)),
        ("2026-1-2", "2026-1-2"),
    ],
)
def test_front_matter_is_read_as_yaml_1_2(written: str, read: object) -> None:
    """#1219: times, codes with a leading zero and `NO` stay texts."""
    front, _, _ = split_front_matter(f"---\nk: {written}\nNO: 1\n---\n")
    assert front == {"k": read, "NO": 1}
    assert type(front["k"]) is type(read)


@pytest.mark.parametrize(
    "text",
    ["1.5e3", "6.02e23", "-.5", "12:30", "01234", "NO", "0x1F", "1_000", "=", "<<", "~", "1."],
)
def test_a_text_survives_a_round_trip(text: str) -> None:
    """#1240: the export puts quotes around what the import would read as something else."""
    root: Doc[Any] = Doc()
    page = uuid.uuid4()
    values = (PlannedValue("k", "text", text), PlannedValue("n", "number", 1.5e30))
    add_items(root, [NewItem(page, "page", "A", properties=values)], None)
    front, _, _ = split_front_matter(front_matter(root, page) + "x")
    assert front == {"k": text, "n": 1.5e30}


@pytest.mark.parametrize("odd", ["!!timestamp x", "!!int ''", "!!float ''", "!!bool x"])
def test_an_odd_yaml_tag_does_not_stop_an_import(odd: str) -> None:
    """#1240: the header is kept as text."""
    assert split_front_matter(f"---\nk: {odd}\n---\nx") == (None, f"k: {odd}", "x")


def test_front_matter_aliases_are_not_expanded() -> None:
    """#536: a YAML alias bomb is not read; the front matter stays as text."""
    bomb = "a: &a [x, x, x, x, x, x, x, x, x, x]\n" + "".join(
        f"{chr(98 + i)}: &{chr(98 + i)} [*{chr(97 + i)}, *{chr(97 + i)}, *{chr(97 + i)}, "
        f"*{chr(97 + i)}, *{chr(97 + i)}, *{chr(97 + i)}, *{chr(97 + i)}, *{chr(97 + i)}, "
        f"*{chr(97 + i)}, *{chr(97 + i)}]\n"
        for i in range(8)
    )
    front, raw, body = split_front_matter(f"---\n{bomb}tags: *i\n---\nCorps\n")
    assert front is None
    assert raw is not None
    assert raw.startswith("a: &a")
    assert body == "Corps\n"
    big = "---\nnote: " + "x" * (MAX_FRONT_MATTER + 1) + "\n---\nCorps\n"
    assert split_front_matter(big)[0] is None


def test_tags_are_scalars() -> None:
    assert _tags(["a", 2, {"b": "c"}, ["d"], True, None, "a", "#e"]) == ["a", "2", "e"]
    assert len(_tags([str(i) for i in range(500)])) == MAX_NOTE_TAGS


def test_zip_directory_checked_before_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#536: the number of entries, duplicates included, and the size of the directory
    are checked before the directory is read."""
    monkeypatch.setattr("trameo.transfer.archive.MAX_MEMBERS", 3)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("same.md", "x")
        for _ in range(3):
            with pytest.warns(UserWarning, match="Duplicate name"):
                archive.writestr("same.md", "x")
    with pytest.raises(ArchiveError) as caught:
        archive_of(tmp_path, buffer.getvalue())
    assert caught.value.code == "archive_too_many_files"
    monkeypatch.setattr("trameo.transfer.archive.MAX_MEMBERS", 100)
    monkeypatch.setattr("trameo.transfer.archive.MAX_DIRECTORY", 100)
    data = zip_bytes({f"{'n' * 40}{i}.md": "x" for i in range(5)})
    with pytest.raises(ArchiveError) as caught:
        archive_of(tmp_path, data)
    assert caught.value.code == "archive_too_large"


@pytest.mark.parametrize("pax", [False, True])
def test_tar_extended_headers_are_bounded(tmp_path: Path, pax: bool) -> None:
    """#536: a GNU long name or a pax header is not read whole past its bound."""
    buffer = io.BytesIO()
    fmt = tarfile.PAX_FORMAT if pax else tarfile.GNU_FORMAT
    with tarfile.open(fileobj=buffer, mode="w", format=fmt) as tar:
        info = tarfile.TarInfo("d/" + "n" * (MAX_TAR_HEADER + 10) + ".md")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(ArchiveError) as caught:
        archive_of(tmp_path, buffer.getvalue(), "a.jex")
    assert caught.value.code == "archive_too_large"
    # A long name within the bound is read.
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=fmt) as tar:
        info = tarfile.TarInfo("d/" + "n" * 300 + ".md")
        info.size = 1
        tar.addfile(info, io.BytesIO(b"x"))
    with archive_of(tmp_path, buffer.getvalue(), "b.jex") as archive:
        assert list(archive.entries) == ["d/" + "n" * 300 + ".md"]


def test_unclosed_wiki_links_stay_linear() -> None:
    """#537: many `[[` without their end do not read the rest of the note each time."""

    def timed(count: int) -> float:
        started = time.perf_counter()
        md("[[" * count + " x]]")
        return time.perf_counter() - started

    # Four times the text, at most eight times the time (sixteen if quadratic).
    assert timed(40_000) < 8 * timed(10_000)


def test_links_by_name_resolved_once(tmp_path: Path) -> None:
    """#537: links by name to a name many notes share are resolved once per folder."""
    count = 4000
    # "Same" is not a path: found by name, among all the notes called so.
    data = zip_bytes({f"v/d{i}/same.md": "[[Same]] [[other]]" for i in range(count)})
    started = time.perf_counter()
    with archive_of(tmp_path, data) as archive:
        plan, _ = build_plan("obsidian", archive, None)
    assert time.perf_counter() - started < 5
    assert len(plan.items) == 2 * count


def test_archive_refuses_booby_trapped_paths(tmp_path: Path) -> None:
    data = zip_bytes({"../evil.md": "x", "/abs.md": "x", "C:/win.md": "x", "ok/a.md": "x"})
    with archive_of(tmp_path, data) as archive:
        assert list(archive.entries) == ["ok/a.md"]


def test_notion_archive_in_several_parts(tmp_path: Path) -> None:
    inner = zip_bytes({"Page 0123456789abcdef0123456789abcdef.md": "# Page\n\nTexte"})
    data = zip_bytes({"Export-Part-1.zip": inner})
    with archive_of(tmp_path, data) as archive:
        plan, _ = build_plan("notion", archive, None)
    assert [i.title for i in plan.items] == ["Page"]


def test_nested_parts_are_spooled_to_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A part is copied by chunks to a temporary file next to the archive, never read
    whole in memory; the temporary files go away with the archive."""
    big = b"x" * (3 * 1024**2)
    inner = zip_bytes(
        {"Page 0123456789abcdef0123456789abcdef.md": "# Page\n\nTexte", "big.bin": big}
    )
    data = zip_bytes({"Export-Part-1.zip": inner, "Export-Part-2.zip": zip_bytes({"b.md": "b"})})
    path = tmp_path / "a.zip"
    path.write_bytes(data)
    monkeypatch.setattr("trameo.transfer.archive._CHUNK", 64 * 1024)
    whole_reads: list[str] = []
    original = zipfile.ZipFile.read

    def read(self: zipfile.ZipFile, name: Any, pwd: bytes | None = None) -> bytes:
        whole_reads.append(str(name))
        return original(self, name, pwd)

    monkeypatch.setattr(zipfile.ZipFile, "read", read)
    with Archive(path) as archive:
        assert sorted(archive.entries) == [
            "Page 0123456789abcdef0123456789abcdef.md",
            "b.md",
            "big.bin",
        ]
        assert whole_reads == []
        entry = archive.get("big.bin")
        assert entry is not None
        assert entry.read() == big
    assert list(tmp_path.iterdir()) == [path]


def test_nested_part_over_the_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("trameo.transfer.archive.MAX_NESTED", 100)
    data = zip_bytes({"Export-Part-1.zip": zip_bytes({"a.md": "a" * 1000})})
    path = tmp_path / "a.zip"
    path.write_bytes(data)
    with pytest.raises(ArchiveError) as caught:
        Archive(path)
    assert caught.value.code == "archive_part_too_large"
    assert list(tmp_path.iterdir()) == [path]


def test_unreadable_nested_part(tmp_path: Path) -> None:
    data = zip_bytes({"Export-Part-1.zip": b"pas une archive"})
    path = tmp_path / "a.zip"
    path.write_bytes(data)
    with pytest.raises(ArchiveError) as caught:
        Archive(path)
    assert caught.value.code == "archive_unreadable"
    assert list(tmp_path.iterdir()) == [path]


def test_note_over_the_bound_is_skipped_unread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A note beyond `MAX_NOTE` is refused on its declared size, never read (#145)."""
    monkeypatch.setattr("trameo.transfer.archive.MAX_NOTE", 100)
    data = zip_bytes({"big.md": "x" * 1000, "small.md": "# Small\n\ntext"})
    reads: list[str] = []
    original = zipfile.ZipFile.open

    def read(self: zipfile.ZipFile, name: Any, *args: Any) -> Any:
        reads.append(str(name))
        return original(self, name, *args)

    monkeypatch.setattr(zipfile.ZipFile, "open", read)
    with archive_of(tmp_path, data) as archive:
        plan, _ = build_plan("markdown", archive, None)
    assert [i.title for i in plan.items] == ["small"]
    assert reads == ["small.md"]
    assert any("big.md" in w for w in plan.warnings)


def test_jex_and_snapshot_over_the_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("trameo.transfer.archive.MAX_NOTE", 100)
    note = f"{1:032x}"
    jex = jex_bytes([(f"{note}.md", f"Note\n\n{'x' * 200}\n\nid: {note}\ntype_: 1")])
    with archive_of(tmp_path, jex, "export.jex") as archive:
        plan, _ = build_plan("joplin", archive, None)
    assert plan.items == []
    assert any(f"{note}.md" in w for w in plan.warnings)
    snapshot = zip_bytes({"doc.snapshot.json": json.dumps({"blocks": {}, "pad": "x" * 200})})
    with archive_of(tmp_path, snapshot, "b.zip") as archive:
        plan, _ = build_plan("affine", archive, None)
    assert plan.items == []
    assert any("doc.snapshot.json" in w for w in plan.warnings)


def test_tar_with_too_many_headers_stops_early(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tar headers are counted while listing (#145): `getmembers()` is never called."""
    monkeypatch.setattr("trameo.transfer.archive.MAX_MEMBERS", 10)

    def getmembers(self: tarfile.TarFile) -> list[tarfile.TarInfo]:
        raise AssertionError("getmembers lists every header first")

    monkeypatch.setattr(tarfile.TarFile, "getmembers", getmembers)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for n in range(50):
            info = tarfile.TarInfo(f"d{n}")
            info.type = tarfile.DIRTYPE
            tar.addfile(info)
    seen: list[str] = []
    original = tarfile.TarFile.next

    def next_member(self: tarfile.TarFile) -> tarfile.TarInfo | None:
        member = original(self)
        if member is not None:
            seen.append(member.name)
        return member

    monkeypatch.setattr(tarfile.TarFile, "next", next_member)
    with pytest.raises(ArchiveError) as caught:
        archive_of(tmp_path, buffer.getvalue(), "a.tar")
    assert caught.value.code == "archive_too_many_files"
    assert len(seen) <= 12


def test_archive_that_is_not_one(tmp_path: Path) -> None:
    path = tmp_path / "x.zip"
    path.write_bytes(b"pas une archive")
    with pytest.raises(ArchiveError):
        Archive(path)


def test_plan_notion(tmp_path: Path) -> None:
    ident = "0123456789abcdef0123456789abcdef"
    other = "fedcba9876543210fedcba9876543210"
    data = zip_bytes(
        {
            f"Projet {ident}.md": "# Projet\n\n"
            f"Voir [Tâches](Projet%20{ident}/Taches%20{other}.csv) "
            f"et [Sous-page](Projet%20{ident}/Sous-page%20{other}.md).",
            f"Projet {ident}/Sous-page {other}.md": "# Sous-page\n\nStatus: Fait\n",
            f"Projet {ident}/Taches {other}.csv": "Nom,Statut\nA,Fait\n",
            f"Projet {ident}/Taches {other}_all.csv": "Nom,Statut\nA,Fait\nB,À faire\n",
        }
    )
    with archive_of(tmp_path, data) as archive:
        plan, _ = build_plan("notion", archive, None)
    by_title = {i.title: i for i in plan.items}
    assert set(by_title) == {"Projet", "Sous-page", "Taches"}
    projet = by_title["Projet"]
    assert by_title["Sous-page"].parent_id == projet.id
    assert by_title["Taches"].parent_id == projet.id
    assert projet.content is not None
    rendered = registry.to_markdown(projet.content)
    assert rendered.startswith("Voir [Tâches](/p/")
    assert "[Sous-page](/p/" in rendered
    table = registry.to_markdown(by_title["Taches"].content or {})
    assert "| B | À faire |" in table


def test_plan_obsidian(tmp_path: Path) -> None:
    data = zip_bytes(
        {
            "Coffre/.obsidian/app.json": "{}",
            "Coffre/Accueil.md": "---\ntags: [projet]\naliases: [Home, ' home ', Maison]\n"
            "description: Page d'entrée\njournal: 2025-02-03\ncreated: 2025-02-03\n"
            "note: 4.5\nlu: true\nsource: https://exemple.org\necheance: 2026-09-03\n"
            "auteur: Ada\nmeta: {a: 1}\n---\n"
            "Voir [[Idées]] et ![[photo.png]] #urgent",
            "Coffre/Notes/Idées.md": "# Idées\n\n## Une idée\n",
            "Coffre/pièces/photo.png": PNG,
            "Coffre/Carte.canvas": '{"nodes": []}',
        }
    )
    with archive_of(tmp_path, data) as archive:
        plan, root = build_plan("obsidian", archive, None)
        assert root == "Coffre"
        by_title = {i.title: i for i in plan.items}
        assert set(by_title) == {"Notes", "Accueil", "Idées", "Carte"}
        accueil = by_title["Accueil"]
        assert accueil.tags == ["projet", "urgent"]
        assert accueil.created_ms == 1738540800000
        # Other names and description of the page (#4), not properties.
        assert accueil.aliases == ["Home", "Maison"]
        assert accueil.description == "Page d'entrée"
        assert accueil.journal == "2025-02-03"
        assert by_title["Idées"].parent_id == by_title["Notes"].id
        assert accueil.content is not None
        # Front matter → page properties (ADR 0014); nested values stay as YAML.
        assert [(v.name, v.type, v.value) for v in accueil.properties] == [
            ("note", "number", 4.5),
            ("lu", "checkbox", True),
            ("source", "url", "https://exemple.org"),
            ("echeance", "date", {"start": "2026-09-03"}),
            ("auteur", "text", "Ada"),
        ]
        first = accueil.content["content"][0]
        assert first["type"] == "importedBlock"
        assert first["attrs"]["source"] == "meta:\n  a: 1"
        assert [f.name for f in plan.files] == ["photo.png"]
        assert plan.files[0].read() == PNG
    assert plan.imported_blocks == 2  # properties and canvas


def jex_bytes(items: list[tuple[str, str]]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, text in items:
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def test_plan_joplin_jex(tmp_path: Path) -> None:
    folder, note, res, tag, link = (f"{n:032x}" for n in range(1, 6))
    data = jex_bytes(
        [
            (f"{folder}.md", f"Carnet\n\nid: {folder}\nparent_id: \ntype_: 2"),
            (
                f"{note}.md",
                f"Ma note\n\nTexte ![image](:/{res}) et [autre](:/{note})\n\nid: {note}\n"
                f"parent_id: {folder}\ncreated_time: 2024-05-06T07:08:09.000Z\ntype_: 1",
            ),
            (
                f"{res}.md",
                f"photo.png\n\nid: {res}\nmime: image/png\nfile_extension: png\ntype_: 4",
            ),
            (f"resources/{res}.png", "PNG"),
            (f"{tag}.md", f"travail\n\nid: {tag}\ntype_: 5"),
            (f"{link}.md", f"id: {link}\nnote_id: {note}\ntag_id: {tag}\ntype_: 6"),
        ]
    )
    with archive_of(tmp_path, data, "export.jex") as archive:
        plan, _ = build_plan("joplin", archive, None)
    by_title = {i.title: i for i in plan.items}
    assert set(by_title) == {"Carnet", "Ma note"}
    ma_note = by_title["Ma note"]
    assert ma_note.parent_id == by_title["Carnet"].id
    assert ma_note.tags == ["travail"]
    assert ma_note.created_ms == 1714979289000
    rendered = registry.to_markdown(ma_note.content or {})
    assert "![image](fichiers/" in rendered
    assert f"(/p/{ma_note.id})" in rendered
    assert [f.name for f in plan.files] == ["photo.png"]


# --- End to end ---------------------------------------------------------------------------


async def _wait(client: httpx.AsyncClient, account: Account, job: str) -> dict[str, Any]:
    for _ in range(200):
        response = await client.get(f"/api/v1/imports/{job}", headers=account.headers)
        body = response.json()
        if body["status"] not in ("pending", "running"):
            return body
        await asyncio.sleep(0.05)
    raise AssertionError("import trop long")


def test_the_values_an_import_cannot_hold_are_counted() -> None:
    """#1220: choices past the most of a property, long texts, properties past the most."""
    rows = [
        (
            uuid.uuid4(),
            [
                PlannedValue("Author", "multiSelect", ["Common", f"Author {n}"]),
                PlannedValue("Notes", "text", "x" * (2001 if n < 2 else 2000)),
            ],
        )
        for n in range(202)
    ]
    losses = Losses()
    write_database(Doc(), [], rows, losses=losses)
    assert losses.warnings() == [
        "Author: 3 value(s) left out, past the 200 choices of a property",
        "Notes: 2 text(s) cut after 2000 characters",
    ]

    values = tuple(PlannedValue(f"P{n}", "number", n) for n in range(202))
    losses = Losses()
    page = NewItem(uuid.uuid4(), "page", "A", properties=values)
    add_items(Doc(), [page], None, losses=losses)
    assert losses.warnings() == [
        f"P{n}: 1 value(s) left out, past the limit of 200 properties" for n in (200, 201)
    ]


def test_the_values_past_those_of_a_page_are_counted() -> None:
    """#1239: a page keeps 50 values of a relation, people, files or a multiple choice."""
    many = [str(uuid.uuid4()) for _ in range(53)]
    planned = [
        PlannedValue("Linked", "relation", [*many, many[0]]),
        PlannedValue("People", "person", many[:50]),
        PlannedValue("Files", "files", [{"url": f"https://e.org/{n}"} for n in range(51)]),
        PlannedValue("Authors", "multiSelect", [f"A{n}" for n in range(52)]),
    ]
    losses = Losses()
    page = uuid.uuid4()
    doc: Doc[Any] = Doc()
    write_database(doc, [], [(page, planned)], losses=losses)
    assert losses.warnings() == [
        f"{name}: {count} value(s) left out, past the 50 values of a page"
        for name, count in (("Linked", 3), ("Files", 1), ("Authors", 2))
    ]
    stored = doc.get("pages", type=Map)[str(page)].to_py()
    assert [len(v) for v in stored.values()] == [50, 50, 50, 50]


@pytest.mark.db
async def test_an_import_says_what_it_left_out(client: httpx.AsyncClient, alice: Account) -> None:
    """#1220: the report of the import holds the values left out."""
    names = ", ".join(f"Author {n}" for n in range(201))
    data = zip_bytes({"A.md": f"---\nauthors: [{names}]\n---\nText"})
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=markdown"
    response = await client.post(url, headers=alice.headers, content=data)
    job = await _wait(client, alice, response.json()["id"])
    assert job["status"] == "done", job
    assert job["report"]["warnings"] == [
        "authors: 1 value(s) left out, past the 200 choices of a property",
        "authors: 150 value(s) left out, past the 50 values of a page",
    ]


@pytest.mark.db
async def test_import_of_an_obsidian_vault(
    client: httpx.AsyncClient, alice: Account, make_account: Any
) -> None:
    data = zip_bytes(
        {
            "Coffre/Accueil.md": "---\ntags: [projet]\nstatut: [actif, suivi]\nnote: 4\n---\n"
            "Voir [[Idées#Une idée]] et ![[photo.png]]",
            "Coffre/Autre.md": "---\nstatut: [actif]\nnote: lue\n---\nTexte",
            "Coffre/Notes/Idées.md": "## Une idée\n\nTexte",
            "Coffre/photo.png": PNG,
        }
    )
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=obsidian&name=coffre.zip"
    response = await client.post(url, headers=alice.headers, content=data)
    assert response.status_code == 202, response.text
    job = await _wait(client, alice, response.json()["id"])
    assert job["status"] == "done", job
    assert job["report"]["pages"] == 3
    assert job["report"]["folders"] == 1
    assert job["report"]["files"] == 1
    assert job["report"]["warnings"] == []

    app = client._transport.app  # type: ignore[attr-defined]
    services = app.state.services
    root = (await services.store.load(alice.root_doc_id)).doc
    tree = {n.title: n for n in read_tree(root)}
    folder = tree["Obsidian import — Coffre — " + tree_date(tree)]
    assert folder.kind == "folder"
    assert str(folder.id) == job["folder_id"]
    assert tree["Notes"].parent_id == folder.id
    assert tree["Idées"].parent_id == tree["Notes"].id
    assert [t.name for t in read_tags(root).tags] == ["projet"]

    accueil = tree["Accueil"]
    exported = await client.get(f"/api/v1/pages/{accueil.id}/markdown", headers=alice.headers)
    assert exported.status_code == 200
    assert f"[Idées](/p/{tree['Idées'].id}#une-idée)" in exported.text
    # Properties (ADR 0014): one definition per name and type, options shared.
    props = {p.name: p for p in read_properties(root)}
    assert {n: p.type for n, p in props.items()} == {
        "statut": "multiSelect",
        "note": "number",
        "note (text)": "text",
    }
    assert [o.name for o in props["statut"].options] == ["actif", "suivi"]
    autre = [(p.name, v) for p, v in page_values(root, tree["Autre"].id)]
    assert autre == [("statut", [props["statut"].options[0].id]), ("note (text)", "lue")]
    assert exported.text.startswith(
        "---\ntags:\n- projet\nstatut:\n- actif\n- suivi\nnote: 4\n---\n\n# Accueil\n"
    )
    page = (await services.store.load(str(accueil.id))).doc
    content = fragment_to_json(page.get("content", type=XmlFragment))
    image = next(n for n in content["content"] if n["type"] == "image")
    served = await client.get(f"/api/v1/files/{image['attrs']['fileId']}", headers=alice.headers)
    assert served.status_code == 200
    assert served.content == PNG

    # A reader cannot import; outside the workspace, the import is invisible.
    shared = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Équipe"})
    assert shared.status_code == 201, shared.text
    reader = await make_account(shared.json()["id"], "viewer")
    refused = await client.post(
        f"/api/v1/workspaces/{shared.json()['id']}/imports?source=obsidian",
        headers=reader.headers,
        content=data,
    )
    assert refused.status_code == 403
    hidden = await client.get(f"/api/v1/imports/{job['id']}", headers=reader.headers)
    assert hidden.status_code == 404
    listed = await client.get(
        f"/api/v1/workspaces/{alice.workspace_id}/imports", headers=alice.headers
    )
    assert listed.json()[0]["id"] == job["id"]


def tree_date(tree: dict[str, Any]) -> str:
    name = next(t for t in tree if t.startswith("Obsidian import"))
    return name.rsplit(" — ", 1)[1]


@pytest.mark.db
async def test_empty_archive_or_lost_body(client: httpx.AsyncClient, alice: Account) -> None:
    """A client that sent bytes the server never got is told so, not "empty archive" (#321)."""
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=markdown"
    empty = await client.post(url, headers=alice.headers, content=b"")
    assert empty.status_code == 400
    assert empty.json()["code"] == "archive_empty"
    lost = await client.post(
        url, headers={**alice.headers, "X-Trameo-Upload-Size": "22528"}, content=b""
    )
    assert lost.status_code == 400
    assert lost.json()["code"] == "upload_lost"


@pytest.mark.db
async def test_archive_unreadable_or_too_large(client: httpx.AsyncClient, alice: Account) -> None:
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=markdown"
    response = await client.post(url, headers=alice.headers, content=b"pas un zip")
    job = await _wait(client, alice, response.json()["id"])
    assert job["status"] == "failed"
    assert "Unreadable" in job["error"]
    assert job["error_code"] == "archive_unreadable"
    app = client._transport.app  # type: ignore[attr-defined]
    settings = app.state.services.settings
    previous = settings.max_import_mb
    settings.max_import_mb = 1
    try:
        big = await client.post(url, headers=alice.headers, content=b"x" * (1024 * 1024 + 1))
        assert big.status_code == 413
    finally:
        settings.max_import_mb = previous
    unknown = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/imports?source=evernote",
        headers=alice.headers,
        content=b"x",
    )
    assert unknown.status_code == 422


@pytest.mark.db
async def test_a_connected_client_sees_the_import_arrive(
    server_url: str, client: httpx.AsyncClient, alice: Account
) -> None:
    from tests.yclient import YClient

    http = server_url.replace("ws://", "http://").split("/sync")[0]
    async with (
        YClient(server_url, alice.root_doc_id, headers=alice.headers) as device,
        httpx.AsyncClient(base_url=http) as live,
    ):
        before = len(device.doc.get("pages", type=Map))
        data = zip_bytes({"Une note.md": "Bonjour"})
        url = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=markdown"
        response = await live.post(url, headers=alice.headers, content=data)
        assert response.status_code == 202, response.text
        assert (await _wait(live, alice, response.json()["id"]))["status"] == "done"
        for _ in range(100):
            if len(device.doc.get("pages", type=Map)) == before + 2:
                break
            await asyncio.sleep(0.05)
        assert len(device.doc.get("pages", type=Map)) == before + 2


def test_image_dimensions() -> None:
    from trameo.transfer.images import image_size

    assert image_size(PNG) == (1, 1)
    assert image_size(b"GIF89a\x10\x00\x20\x00") == (16, 32)
    jpeg = b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc0\x00\x11\x08\x00\x30\x00\x40\x03"
    assert image_size(jpeg + b"\x00" * 12) == (64, 48)
    assert image_size(b"pas une image") is None


def test_plan_affine_markdown(tmp_path: Path) -> None:
    """AFFiNE's Markdown export: `index.md`, title first as `# `, then the content."""
    data = zip_bytes(
        {
            "index.md": "# Test\n\n# Test\n\nThis is a test page !\n\n![](assets/a=.png)\n",
            "assets/a=.png": PNG,
        }
    )
    with archive_of(tmp_path, data) as archive:
        plan, _ = build_plan("affine", archive, None)
    [page] = plan.items
    assert page.title == "Test"
    rendered = registry.to_markdown(page.content or {})
    assert rendered.startswith("# Test\n\nThis is a test page !")
    assert [f.name for f in plan.files] == ["a=.png"]


def _text(value: str, **attributes: Any) -> dict[str, Any]:
    op: dict[str, Any] = {"insert": value}
    if attributes:
        op["attributes"] = attributes
    return {"$blocksuite:internal:text$": True, "delta": [op]}


def _block(flavour: str, children: list[Any] | None = None, **props: Any) -> dict[str, Any]:
    return {
        "type": "block",
        "id": uuid.uuid4().hex[:10],
        "flavour": flavour,
        "version": 1,
        "props": props,
        "children": children or [],
    }


def test_plan_affine_snapshot(tmp_path: Path) -> None:
    """AFFiNE snapshot (BlockSuite): structure of a real AFFiNE 0.27 export."""
    other = {
        "type": "page",
        "meta": {"id": "DocB", "title": "Autre", "createDate": 1, "tags": []},
        "blocks": _block(
            "affine:page",
            [_block("affine:note", [_block("affine:paragraph", type="text", text=_text("B"))])],
            title=_text("Autre"),
        ),
    }
    note = _block(
        "affine:note",
        [
            _block("affine:paragraph", type="h2", text=_text("Section")),
            {
                **_block("affine:paragraph", type="text"),
                "props": {
                    "type": "text",
                    "text": {
                        "$blocksuite:internal:text$": True,
                        "delta": [
                            {"insert": "gras", "attributes": {"bold": True}},
                            {"insert": " "},
                            {
                                "insert": "rouge",
                                "attributes": {
                                    "color": "var(--affine-text-highlight-foreground-red)"
                                },
                            },
                            {"insert": " ", "attributes": {"latex": "x^2"}},
                            {
                                "insert": " ",
                                "attributes": {
                                    "reference": {"type": "LinkedPage", "pageId": "DocB"}
                                },
                            },
                            {
                                "insert": " ",
                                "attributes": {
                                    "reference": {"type": "LinkedPage", "pageId": "Absent"}
                                },
                            },
                        ],
                    },
                    "textAlign": "center",
                },
            },
            _block("affine:code", text=_text('printf "x"'), language="shellscript"),
            _block("affine:list", type="numbered", text=_text("un"), order=1, checked=False),
            _block("affine:list", type="numbered", text=_text("deux"), order=2, checked=False),
            _block("affine:list", type="todo", text=_text("tâche"), checked=True),
            _block(
                "affine:callout",
                [_block("affine:paragraph", type="text", text=_text("Note"))],
                icon={"type": "emoji", "unicode": "💡"},
                backgroundColorName="red",
                text=_text(""),
            ),
            _block("affine:image", sourceId="img=", width=40, height=24, caption=""),
            _block(
                "affine:attachment", sourceId="doc=", name="rapport.pdf", type="application/pdf"
            ),
            _block("affine:embed-linked-doc", pageId="DocB"),
            _block("affine:frame"),
        ],
    )
    surface = _block(
        "affine:surface",
        elements={
            "s1": {
                "type": "shape",
                "text": {"affine:surface:text": True, "delta": [{"insert": "Idée"}]},
            }
        },
    )
    main = {
        "type": "page",
        "meta": {"id": "DocA", "title": "Principal", "createDate": 1796079928589, "tags": []},
        "blocks": _block("affine:page", [surface, note], title=_text("Principal")),
    }
    data = zip_bytes(
        {
            "Principal-DocA.snapshot.json": json.dumps(main),
            "Autre-DocB.snapshot.json": json.dumps(other),
            "assets/img=.png": PNG,
            "assets/doc=.pdf": b"%PDF-1.4",
        }
    )
    with archive_of(tmp_path, data) as archive:
        plan, _ = build_plan("affine", archive, None)
    by_title = {i.title: i for i in plan.items}
    assert set(by_title) == {"Autre", "Principal"}
    principal = by_title["Principal"]
    assert principal.created_ms == 1796079928589
    rendered = registry.to_markdown(principal.content or {})
    autre = by_title["Autre"].id
    # The formula and the links replace the character that carries them in AFFiNE.
    assert rendered.startswith(f"## Section\n\n**gras** rouge$x^2$[Autre](/p/{autre})")
    assert f"[Autre](/p/{autre})" in rendered
    assert "\\[document AFFiNE Absent\\]" in rendered
    assert '```bash\nprintf "x"\n```' in rendered
    assert "1. un\n2. deux" in rendered
    assert "- [x] tâche" in rendered
    assert "> [!CAUTION]\n> Note" in rendered
    assert "[rapport.pdf](fichiers/" in rendered
    assert rendered.rstrip().endswith("- Idée")
    content = principal.content or {}
    image = next(n for n in content["content"] if n["type"] == "image")
    assert image["attrs"]["naturalWidth"] == 40
    text = json.dumps(content, ensure_ascii=False)
    assert '"textColor", "attrs": {"color": "red"}' in text
    assert '"icon": "💡"' in text
    assert sorted(f.name for f in plan.files) == ["img=.png", "rapport.pdf"]
    assert plan.imported_blocks == 2  # unknown block (affine:frame) and whiteboard
    centered = next(n for n in content["content"] if (n.get("attrs") or {}).get("textAlign"))
    assert centered["attrs"]["textAlign"] == "center"
    assert any("Absent" in w for w in plan.warnings)


def test_plan_affine_snapshot_database(tmp_path: Path) -> None:
    """A database in a snapshot becomes a Trameo database under its page (ADR 0018)."""
    column = {"id": "c1", "name": "Fait", "type": "checkbox", "data": {}}
    database = _block(
        "affine:database",
        [_block("affine:paragraph", type="text", text=_text("Ligne"))],
        title=_text("Suivi"),
        columns=[column],
        cells={},
        views=[{"id": "v", "name": "Table", "mode": "table", "columns": []}],
    )
    database["props"]["cells"] = {database["children"][0]["id"]: {"c1": {"value": True}}}
    doc = {
        "type": "page",
        "meta": {"id": "D", "title": "Page", "createDate": 1, "tags": []},
        "blocks": _block("affine:page", [_block("affine:note", [database])], title=_text("Page")),
    }
    with archive_of(tmp_path, zip_bytes({"Page-D.snapshot.json": json.dumps(doc)})) as archive:
        plan, _ = build_plan("affine", archive, None)
    page, base, row = plan.items
    assert (base.kind, base.title, base.parent_id) == ("database", "Suivi", page.id)
    assert (row.title, row.parent_id) == ("Ligne", base.id)
    assert [(v.name, v.value) for v in row.properties] == [("Fait", True)]
    assert (page.content or {})["content"][0]["type"] == "databaseView"


def test_odd_values_do_not_stop_an_import(tmp_path: Path) -> None:
    """One value that cannot be read is left out, and the rest is imported (#984)."""
    text = _block("affine:paragraph", type="text", text=_text("kept"))
    page = _block("affine:page", [_block("affine:note", [text]), {**text, "children": 3}])
    untitled = {**page, "props": ["x"]}
    surface = {**_block("affine:surface"), "children": ["x", text]}
    snapshots = {
        "a.snapshot.json": {"meta": {"createDate": 10**400}, "blocks": untitled},
        "b.snapshot.json": {"meta": {"title": "B"}, "blocks": {**page, "children": 3}},
        "c.snapshot.json": {"meta": {"title": "C"}, "blocks": {**page, "children": [surface]}},
    }
    archive = archive_of(tmp_path, zip_bytes({k: json.dumps(v) for k, v in snapshots.items()}))
    with archive:
        plan, _ = build_plan("affine", archive, None)
    found = {i.title: i for i in plan.items}
    assert len(found) == 3
    assert "kept" in json.dumps(found["C"].content)
    first = next(i for i in plan.items if i.title not in ("B", "C"))
    assert first.created_ms is None
    assert "kept" in json.dumps(first.content)

    notes = {"n.md": f"---\ncreated: {10**400}\n---\nText", "o.md": "Other"}
    with archive_of(tmp_path, zip_bytes(notes), "n.zip") as archive:
        plan, _ = build_plan("markdown", archive, None)
    assert [i.created_ms for i in plan.items if i.kind == "page"] == [None, None]


def test_front_matter_icons_keep_only_known_native_names() -> None:
    """#464: a name Trameo does not draw (`constructor`…) is dropped on import."""
    from trameo.transfer.sources import _front_icon

    assert _front_icon("icon:star:red") == "icon:star:red"
    assert _front_icon("icon:star") == "icon:star"
    assert _front_icon("icon:constructor") is None
    assert _front_icon("icon:tostring:red") is None
    assert _front_icon("🚀") == "🚀"


def test_native_icon_names_are_those_of_the_client() -> None:
    import re
    from pathlib import Path

    from trameo.core.native_icons import NATIVE_ICON_NAMES

    source = (Path(__file__).parents[2] / "packages/editor/src/icons.tsx").read_text()
    body = source[source.index("export const NATIVE_ICONS") :]
    body = body[: body.index("};")]
    client = set(re.findall(r'^\s+"?([a-z0-9-]+)"?:\s', body, re.MULTILINE))
    assert client == NATIVE_ICON_NAMES


@pytest.mark.db
async def test_an_archive_that_starts_no_import_is_removed(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = app.state.services
    imports = f"/api/v1/workspaces/{alice.workspace_id}/imports?source=markdown"
    named = await client.post(
        f"{imports}&name=a%00b.zip", headers=alice.headers, content=zip_bytes({"a.md": "x"})
    )
    assert named.status_code == 202, named.text
    assert named.json()["archive_name"] == "ab.zip"
    assert (await _wait(client, alice, named.json()["id"]))["status"] == "done"

    async def fails(*_args: object) -> None:
        raise RuntimeError("no database")

    monkeypatch.setattr(services.imports, "create", fails)
    before = set(services.settings.imports_dir.glob("*.part"))
    with pytest.raises(RuntimeError):
        await client.post(imports, headers=alice.headers, content=zip_bytes({"a.md": "x"}))
    assert set(services.settings.imports_dir.glob("*.part")) == before
