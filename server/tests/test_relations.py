"""Relation properties (#318): values are page ids, shown by the pages' titles."""

from typing import Any
from uuid import uuid4

import pytest
from pycrdt import Doc

from trameo.api.v1.pages import database_csv
from trameo.core.planned import PlannedColumn, PlannedValue
from trameo.documents.properties import (
    PropertyDef,
    PropertyWriter,
    formula_results,
    normalize_value,
    write_database,
)
from trameo.documents.rows import RowError, stored_value
from trameo.documents.tree import NewItem, add_items

PAGE = "0193a000-0000-7000-8000-0000000000a1"
OTHER = "0193a000-0000-7000-8000-0000000000a2"


def test_values_are_page_ids() -> None:
    prop = PropertyDef("p", "Projet", "relation", "filled", "a0")
    assert normalize_value(prop, [PAGE, "pas un id", PAGE, 3]) == [PAGE]
    assert normalize_value(prop, []) is None
    assert normalize_value(prop, PAGE) is None


def test_api_values_are_checked() -> None:
    column = PropertyDef("p", "Projet", "relation", "filled", "a0", single=True)
    writer = PropertyWriter(Doc())
    assert stored_value(writer, column, [PAGE], []) == [PAGE]
    with pytest.raises(RowError, match="page ids"):
        stored_value(writer, column, ["nope"], [])
    with pytest.raises(RowError, match="single page"):
        stored_value(writer, column, [PAGE, OTHER], [])


def test_formula_reads_titles() -> None:
    relation = PropertyDef("r", "Projet", "relation", "filled", "a0")
    total = PropertyDef("f", "Résumé", "formula", "filled", "a1", formula='"→ " + prop("Projet")')
    results = formula_results(
        [relation, total], {"r": [PAGE, OTHER]}, titles={PAGE: "Lancement", OTHER: "Suivi"}
    )
    assert results["f"].value == "→ Lancement, Suivi"


def test_csv_gives_titles() -> None:
    root: Doc[Any] = Doc()
    db: Doc[Any] = Doc()
    base, row, target = uuid4(), uuid4(), uuid4()
    add_items(
        root,
        [
            NewItem(base, "database", "Tâches"),
            NewItem(row, "page", "Écrire", parent_id=base),
            NewItem(target, "page", "Lancement"),
        ],
        None,
    )
    gone = "0193a000-0000-7000-8000-0000000000ff"
    write_database(
        db,
        [PlannedColumn("Projet", "relation")],
        [(row, [PlannedValue("Projet", "relation", [str(target), gone])])],
    )
    assert database_csv(root, db, base).splitlines() == ["Name,Projet", "Écrire,Lancement"]
