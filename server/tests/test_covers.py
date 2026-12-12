"""Page cover (#15): validation, references of its file, imports and export."""

import io
import zipfile
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from pycrdt import Doc, Map

from trameo.api.v1.pages import front_matter
from trameo.core.planned import Cover
from trameo.documents.covers import (
    cover_file_ids,
    cover_ref_key,
    icon_file_id,
    page_cover,
    read_cover,
)
from trameo.documents.tree import NewItem, add_items
from trameo.transfer import Archive, build_plan

FILE = UUID("0f9c8a5e-6b1d-4c3e-9a2f-1b2c3d4e5f60")
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00"
    b"\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00"
    b"\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_reading_is_validated() -> None:
    assert read_cover({"fileId": str(FILE), "name": "a.png", "position": 20}) == Cover(
        FILE, "a.png", None, 20.0
    )
    assert read_cover({"url": "https://example.org/a.jpg"}) == Cover(
        None, None, "https://example.org/a.jpg", 50.0
    )
    assert read_cover({"url": "http://example.org/a.jpg"}) is None
    assert read_cover({"url": "javascript:alert(1)"}) is None
    assert read_cover({"fileId": "x"}) is None
    assert read_cover({"url": "https://example.org/a.jpg", "position": 400}).position == 100  # type: ignore[union-attr]
    assert read_cover("https://example.org/a.jpg") is None


def _root() -> Doc[Any]:
    return Doc()


def test_written_on_import_and_recorded_as_reference() -> None:
    doc = _root()
    page = uuid4()
    add_items(
        doc,
        [
            NewItem(page, "page", "Avec couverture", cover=Cover(FILE, "a.png", None, 30.0)),
            NewItem(uuid4(), "page", "Lien", cover=Cover(None, None, "https://example.org/b.jpg")),
        ],
        None,
    )
    assert page_cover(doc, page) == Cover(FILE, "a.png", None, 30.0)
    assert cover_file_ids(doc) == {FILE}
    # Removed from the page: no longer referenced.
    doc.get("pages", type=Map)[str(page)].pop("cover")
    assert cover_file_ids(doc) == set()
    assert cover_ref_key(page) == cover_ref_key(page) != page


def test_export_in_the_yaml_front_matter() -> None:
    doc = _root()
    page = uuid4()
    add_items(
        doc, [NewItem(page, "page", "P", cover=Cover(FILE, "ciel bleu.png", None, 25.0))], None
    )
    assert front_matter(doc, page) == (
        "---\ncover: fichiers/0f9c8a5e-ciel-bleu.png\ncover_position: 25.0\n---\n\n"
    )
    other = uuid4()
    add_items(
        doc, [NewItem(other, "page", "Q", cover=Cover(None, None, "https://e.org/x.jpg"))], None
    )
    assert front_matter(doc, other) == "---\ncover: https://e.org/x.jpg\n---\n\n"


def _zip(files: dict[str, bytes | str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def test_import_of_obsidian_and_markdown_covers(tmp_path: Path) -> None:
    data = _zip(
        {
            "Coffre/.obsidian/app.json": "{}",
            "Coffre/Banners.md": '---\nbanner: "![[ciel.png]]"\nbanner_y: 0.25\n---\nTexte',
            "Coffre/Pixel.md": '---\nbanner: "[[ciel.png|ciel]]"\nbanner-y: 70\n---\nTexte',
            "Coffre/Lien.md": "---\ncover: https://example.org/montagne.jpg\n---\nTexte",
            "Coffre/Export.md": "---\ncover: pieces/ciel.png\ncover_position: 10\n---\nTexte",
            "Coffre/Absente.md": "---\nbanner: introuvable.png\n---\nTexte",
            "Coffre/pieces/ciel.png": PNG,
        }
    )
    path = tmp_path / "coffre.zip"
    path.write_bytes(data)
    with Archive(path) as archive:
        plan, _ = build_plan("obsidian", archive, None)
    items = {i.title: i for i in plan.items}
    ciel = next(f for f in plan.files if f.name == "ciel.png")
    assert items["Banners"].cover == Cover(ciel.id, "ciel.png", None, 25.0)
    assert items["Pixel"].cover == Cover(ciel.id, "ciel.png", None, 70.0)
    assert items["Export"].cover == Cover(ciel.id, "ciel.png", None, 10.0)
    assert items["Lien"].cover == Cover(None, None, "https://example.org/montagne.jpg", 50.0)
    assert items["Absente"].cover is None
    assert any("cover image not found" in w for w in plan.warnings)
    # Cover keys are not page properties; an image not found keeps its value as one.
    assert [(i.title, [v.name for v in i.properties]) for i in plan.items if i.properties] == [
        ("Absente", ["banner"])
    ]
    assert len([f for f in plan.files if f.name == "ciel.png"]) == 1


def test_image_icons_are_references_exported_and_imported(tmp_path: Path) -> None:
    """#22: an image icon is `file:<uuid>`, referenced like a cover, exported as the image
    of the archive and read back by the import."""
    assert icon_file_id(f"file:{FILE}") == FILE
    assert icon_file_id("file:nope") is None
    assert icon_file_id("🚀") is None
    assert icon_file_id(None) is None
    doc = _root()
    page = uuid4()
    add_items(doc, [NewItem(page, "page", "Icône", icon=f"file:{FILE}")], None)
    assert cover_file_ids(doc) == {FILE}
    assert front_matter(doc, page, identity=True).startswith(
        "---\ntitle: Icône\nicon: fichiers/0f9c8a5e-icon.png\n"
    )
    doc.get("pages", type=Map)[str(page)]["icon"] = "🚀"
    assert cover_file_ids(doc) == set()

    data = _zip(
        {
            "Export/Icône.md": "---\nicon: fichiers/0f9c8a5e-icon.png\n---\nTexte",
            "Export/Emoji.md": "---\nicon: 🚀\n---\nTexte",
            "Export/Absente.md": "---\nicon: fichiers/absente.png\n---\nTexte",
            "Export/fichiers/0f9c8a5e-icon.png": PNG,
        }
    )
    path = tmp_path / "export.zip"
    path.write_bytes(data)
    with Archive(path) as archive:
        plan, _ = build_plan("markdown", archive, None)
    items = {i.title: i for i in plan.items}
    image = next(f for f in plan.files if f.name == "0f9c8a5e-icon.png")
    assert items["Icône"].icon == f"file:{image.id}"
    assert items["Emoji"].icon == "🚀"
    assert items["Absente"].icon is None
