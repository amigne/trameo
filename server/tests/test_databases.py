"""Databases (#17): the document written at import and the CSV export."""

from typing import Any
from uuid import uuid4

import pytest
from pycrdt import Doc, Map

from trameo.api.v1.pages import csv_cell, database_csv
from trameo.core.planned import PlannedColumn, PlannedValue
from trameo.documents.properties import write_database
from trameo.documents.tree import NewItem, add_items


def test_export_csv() -> None:
    root: Doc[Any] = Doc()
    db: Doc[Any] = Doc()
    base, first, second, trashed = uuid4(), uuid4(), uuid4(), uuid4()
    add_items(
        root,
        [
            NewItem(base, "database", "Livres"),
            NewItem(first, "page", "Dune", parent_id=base),
            NewItem(second, "page", "Fondation, tome 1", parent_id=base),
            NewItem(trashed, "page", "Jeté", parent_id=base),
        ],
        None,
    )
    root.get("pages", type=Map)[str(trashed)]["trashedAt"] = 1.0
    write_database(
        db,
        [
            PlannedColumn("Pages", "number", number_format="thousands"),
            PlannedColumn("Statut", "select", (("Lu", "green"), ("À lire", "gray"))),
            PlannedColumn("Lu", "checkbox"),
            PlannedColumn("Fin", "date"),
            PlannedColumn("Thèmes", "multiSelect"),
        ],
        [
            (
                first,
                [
                    PlannedValue("Pages", "number", 600.0),
                    PlannedValue("Statut", "select", "Lu"),
                    PlannedValue("Lu", "checkbox", True),
                    PlannedValue("Fin", "date", {"start": "2026-03-01"}),
                    PlannedValue("Thèmes", "multiSelect", ["désert", "politique"]),
                ],
            ),
            (second, [PlannedValue("Lu", "checkbox", False)]),
        ],
    )
    assert database_csv(root, db, base).splitlines() == [
        "Name,Pages,Statut,Lu,Fin,Thèmes",
        'Dune,600,Lu,Yes,2026-03-01,"désert, politique"',
        '"Fondation, tome 1",,,No,,',
    ]


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r"])
def test_csv_cell_neutralizes_formulas(start: str) -> None:
    assert csv_cell(f"{start}HYPERLINK(1)") == f"'{start}HYPERLINK(1)"
    assert csv_cell(f"a{start}b") == f"a{start}b"


def test_export_csv_neutralizes_formulas_but_keeps_numbers() -> None:
    """CSV injection (#207): text cells starting a formula get a `'`; numbers stay."""
    root: Doc[Any] = Doc()
    db: Doc[Any] = Doc()
    base, row = uuid4(), uuid4()
    add_items(
        root,
        [
            NewItem(base, "database", "Comptes"),
            NewItem(row, "page", "=1+1", parent_id=base),
        ],
        None,
    )
    write_database(
        db,
        [
            PlannedColumn("@Note", "text"),
            PlannedColumn("Solde", "number"),
            PlannedColumn("Tags", "multiSelect"),
        ],
        [
            (
                row,
                [
                    PlannedValue("@Note", "text", '=HYPERLINK("http://x")'),
                    PlannedValue("Solde", "number", -12.5),
                    PlannedValue("Tags", "multiSelect", ["-a", "b"]),
                ],
            )
        ],
    )
    assert database_csv(root, db, base).splitlines() == [
        "Name,'@Note,Solde,Tags",
        '\'=1+1,"\'=HYPERLINK(""http://x"")",-12.5,"\'-a, b"',
    ]
