"""Files properties (#24): validation, file references kept by the clean-up, exports, and
imports from AFFiNE backups and Notion."""

from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from pycrdt import Array, Doc, Map, Text

from trameo.api.bootstrap import page_file_ids
from trameo.api.v1.pages import database_csv, front_matter
from trameo.core.planned import PlannedColumn, PlannedValue
from trameo.documents.covers import cover_file_ids
from trameo.documents.properties import file_items, write_database
from trameo.documents.tree import NewItem, add_items
from trameo.transfer.affine_backup import Backup
from trameo.transfer.notion import planned_column, planned_property

from .test_import_affine_backup import SPACE, block, root_doc, write_backup

PHOTO = "0193a000-0000-7000-8000-0000000000a1"
NOTICE = "0193a000-0000-7000-8000-0000000000a2"


def test_items_are_files_or_links() -> None:
    raw = [
        {"fileId": PHOTO, "name": " photo.png ", "type": "image/png"},
        {"fileId": PHOTO, "name": "again"},  # repeated
        {"fileId": NOTICE, "name": "", "type": "pas un type"},
        {"url": "https://example.org/a.pdf", "name": "A"},
        {"url": "javascript:alert(1)", "name": "x"},
        {"name": "sans fichier"},
        "texte",
    ]
    assert file_items(raw) == [
        {"fileId": PHOTO, "name": "photo.png", "type": "image/png"},
        {"fileId": NOTICE, "name": "fichier"},
        {"url": "https://example.org/a.pdf", "name": "A"},
    ]


def _workspace() -> tuple[Doc[Any], Doc[Any], UUID, UUID]:
    root: Doc[Any] = Doc()
    db: Doc[Any] = Doc()
    base, row, page = uuid4(), uuid4(), uuid4()
    add_items(
        root,
        [
            NewItem(base, "database", "Biens"),
            NewItem(row, "page", "Vélo", parent_id=base),
            NewItem(
                page,
                "page",
                "Notes",
                properties=(
                    PlannedValue("Pièces", "files", [{"fileId": NOTICE, "name": "notice.pdf"}]),
                ),
            ),
        ],
        None,
    )
    write_database(
        db,
        [PlannedColumn("Photos", "files")],
        [
            (
                row,
                [
                    PlannedValue(
                        "Photos",
                        "files",
                        [
                            {"fileId": PHOTO, "name": "vélo.png", "type": "image/png"},
                            {"url": "https://example.org/facture", "name": "Facture"},
                        ],
                    )
                ],
            )
        ],
    )
    return root, db, base, page


def test_files_are_references() -> None:
    """The clean-up keeps the files named by property values: root entries (with the
    covers) and database rows (with the content of pages)."""
    root, db, _, _ = _workspace()
    assert cover_file_ids(root) == {UUID(NOTICE)}
    assert page_file_ids(db) == {UUID(PHOTO)}


def test_exports() -> None:
    root, db, base, page = _workspace()
    assert database_csv(root, db, base).splitlines() == [
        "Nom,Photos",
        'Vélo,"vélo.png, Facture"',
    ]
    assert "Pièces:\n- fichiers/0193a000-notice.pdf\n" in front_matter(root, page)


def test_affine_image_and_attachment_columns(tmp_path: Path) -> None:
    doc = Doc()
    store = doc.get("blocks", type=Map)
    store["root"] = block("root", "affine:page", ["note"], title=Text("Biens"))
    store["note"] = block("note", "affine:note", ["db"])
    store["r1"] = block("r1", "affine:paragraph", type="text", text=Text("Vélo"))
    columns = Array(
        [
            Map({"id": "c1", "name": "Photo", "type": "image", "data": Map()}),
            Map({"id": "c2", "name": "Pièces", "type": "attachment", "data": Map()}),
        ]
    )
    attachments = Map(
        {
            "b2": Map(
                {"id": "b2", "name": "facture.pdf", "mime": "application/pdf", "order": "a1"}
            ),
            "b3": Map({"id": "b3", "name": "notice.pdf", "mime": "application/pdf", "order": "a0"}),
            "gone": Map({"id": "gone", "name": "absent.pdf", "order": "a2"}),
        }
    )
    cells = Map(
        {
            "r1": Map(
                {
                    "c1": Map({"columnId": "c1", "value": "b1"}),
                    "c2": Map({"columnId": "c2", "value": attachments}),
                }
            )
        }
    )
    views = Array([Map({"id": "v1", "name": "Table", "mode": "table", "columns": Array()})])
    store["db"] = block(
        "db",
        "affine:database",
        ["r1"],
        title=Text("Biens"),
        columns=columns,
        cells=cells,
        views=views,
    )
    path = write_backup(
        tmp_path / "Biens.affine",
        {SPACE: root_doc("Biens", [{"id": "p", "title": "Biens"}], {}), "p": doc.get_update()},
        {
            "b1": (b"\x89PNG", "image/png"),
            "b2": (b"%PDF-2", "application/pdf"),
            "b3": (b"%PDF-3", "application/pdf"),
        },
    )
    backup = Backup(path)
    try:
        plan, _ = backup.plan(None)
    finally:
        backup.close()
    database = next(i for i in plan.items if i.kind == "database")
    assert [(c.name, c.type) for c in database.columns] == [
        ("Photo", "files"),
        ("Pièces", "files"),
    ]
    row = next(i for i in plan.items if i.parent_id == database.id)
    values = {v.name: v.value for v in row.properties}
    by_id = {str(f.id): f for f in plan.files}
    photo = values["Photo"][0]
    assert by_id[photo["fileId"]].media_type == "image/png"
    assert photo["type"] == "image/png"
    assert [i["name"] for i in values["Pièces"]] == ["notice.pdf", "facture.pdf"]
    assert any("fichier introuvable dans la colonne « Pièces »" in w for w in plan.warnings)


def test_notion_files() -> None:
    assert planned_column("Pièces", {"type": "files", "files": {}}) == PlannedColumn(
        "Pièces", "files"
    )
    prop = {
        "type": "files",
        "files": [
            {
                "name": "plan.pdf",
                "type": "file",
                "file": {"url": "https://s3/plan.pdf"},
                # Set by the reader once the file is downloaded.
                "trameo_file": {"fileId": NOTICE, "name": "plan.pdf", "type": "application/pdf"},
            },
            {"name": "", "type": "external", "external": {"url": "https://example.org/x"}},
            {"name": "perdu.pdf", "type": "file", "file": {"url": "https://s3/perdu.pdf"}},
        ],
    }
    assert planned_property("Pièces", prop, lambda _: None) == PlannedValue(
        "Pièces",
        "files",
        [
            {"fileId": NOTICE, "name": "plan.pdf", "type": "application/pdf"},
            {"url": "https://example.org/x", "name": "https://example.org/x"},
        ],
    )
