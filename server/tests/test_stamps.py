"""Created / edited times and authors (ADR 0022): computed columns read from the root
entry of each item, kept by imports."""

from typing import Any
from uuid import uuid4

from pycrdt import Doc, Map

from trameo.api.v1.pages import database_csv
from trameo.core.planned import PlannedColumn
from trameo.documents.properties import page_values, readable_value, root_entry, write_database
from trameo.documents.tree import NewItem, add_items
from trameo.transfer.notion import planned_column, planned_property

ALICE = "00000000-0000-4000-8000-00000000000a"
BOB = "00000000-0000-4000-8000-00000000000b"
CREATED = 1_767_225_600_000.0  # 2026-01-01T00:00Z
EDITED = 1_780_315_200_000.0  # 2026-06-01T12:00Z


def test_imported_items_keep_their_author_and_times() -> None:
    root: Doc[Any] = Doc()
    page = uuid4()
    add_items(
        root,
        [NewItem(page, "page", "P", created_ms=CREATED, edited_ms=EDITED)],
        None,
        created_by=uuid4(),
    )
    entry = root.get("pages", type=Map)[str(page)]
    assert isinstance(entry["createdBy"], str)
    assert entry["createdAt"] == CREATED
    assert entry["editedAt"] == EDITED
    assert "editedBy" not in entry


def test_computed_columns_in_csv() -> None:
    root: Doc[Any] = Doc()
    base, x, y = uuid4(), uuid4(), uuid4()
    add_items(
        root,
        [
            NewItem(base, "database", "Base"),
            NewItem(x, "page", "X", parent_id=base, created_ms=CREATED),
            NewItem(y, "page", "Y", parent_id=base, created_ms=CREATED, edited_ms=EDITED),
        ],
        None,
    )
    pages = root.get("pages", type=Map)
    pages[str(x)]["createdBy"] = ALICE
    pages[str(y)]["createdBy"] = ALICE
    pages[str(y)]["editedBy"] = BOB
    db: Doc[Any] = Doc()
    write_database(
        db,
        [
            PlannedColumn("Créé le", "createdTime"),
            PlannedColumn("Modifié le", "editedTime"),
            PlannedColumn("Créé par", "createdBy"),
            PlannedColumn("Modifié par", "editedBy"),
        ],
        [(x, []), (y, [])],
    )
    values = {p.name: v for p, v in page_values(db, y, root_entry(root, y))}
    assert values == {
        "Créé le": {"start": "2026-01-01T00:00Z"},
        "Modifié le": {"start": "2026-06-01T12:00Z"},
        "Créé par": [ALICE],
        "Modifié par": [BOB],
    }
    # Without the root entry, no value.
    assert page_values(db, y) == []
    people = {ALICE: "Alice", BOB: "Bob"}
    created = next(p for p, _ in page_values(db, y, root_entry(root, y)) if p.name == "Créé par")
    assert readable_value(created, [ALICE], people) == ["Alice"]
    assert database_csv(root, db, base, people).splitlines() == [
        "Name,Créé le,Modifié le,Créé par,Modifié par",
        # Never edited: the creation.
        "X,2026-01-01T00:00:00Z,2026-01-01T00:00:00Z,Alice,Alice",
        "Y,2026-01-01T00:00:00Z,2026-06-01T12:00:00Z,Alice,Bob",
    ]


def test_notion_times_become_computed_columns() -> None:
    assert planned_column("Créé", {"type": "created_time", "created_time": {}}) == PlannedColumn(
        "Créé", "createdTime"
    )
    assert planned_column(
        "Modifié", {"type": "last_edited_time", "last_edited_time": {}}
    ) == PlannedColumn("Modifié", "editedTime")
    value = {"type": "last_edited_time", "last_edited_time": "2026-01-02T03:04:00.000Z"}
    assert planned_property("Modifié", value, lambda _: None) is None
