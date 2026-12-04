"""Properties carried by each page (ADR 0017): empty ones kept on import and export."""

from typing import Any
from uuid import uuid4

from pycrdt import Doc

from trameo.api.v1.pages import front_matter
from trameo.core.planned import PlannedValue
from trameo.documents.properties import page_properties, page_values, read_properties
from trameo.documents.tree import NewItem, add_items
from trameo.transfer.sources import front_matter_property


def test_empty_front_matter_values_stay_on_the_page() -> None:
    assert front_matter_property("Statut", None) == PlannedValue("Statut", "text", None)
    assert front_matter_property("Statut", "  ") == PlannedValue("Statut", "text", None)
    assert front_matter_property("Liste", []) == PlannedValue("Liste", "multiSelect", None)


def test_carried_empty_and_round_trip() -> None:
    doc: Doc[Any] = Doc()
    page, other = uuid4(), uuid4()
    add_items(
        doc,
        [
            NewItem(
                page,
                "page",
                "P",
                properties=(
                    PlannedValue("Montant", "number", 3),
                    PlannedValue("Statut", "text", None),
                    # An empty value reuses the property of that name, whatever its type.
                    PlannedValue("Montant", "text", None),
                ),
            ),
            NewItem(other, "page", "Q", properties=(PlannedValue("Statut", "text", "Ouvert"),)),
        ],
        None,
    )
    assert [p.name for p in read_properties(doc)] == ["Montant", "Statut"]
    assert [(p.name, v) for p, v in page_properties(doc, page)] == [
        ("Montant", 3),
        ("Statut", None),
    ]
    assert [p.name for p, _ in page_values(doc, page)] == ["Montant"]
    assert front_matter(doc, page) == "---\nMontant: 3\nStatut:\n---\n\n"
    assert front_matter(doc, other) == "---\nStatut: Ouvert\n---\n\n"


def test_aliases_and_description_in_front_matter() -> None:
    doc: Doc[Any] = Doc()
    page = uuid4()
    add_items(
        doc,
        [
            NewItem(
                page,
                "page",
                "P",
                description="Résumé",
                aliases=("Autre", " autre ", "Alt"),
                journal="2026-12-04",
            )
        ],
        None,
    )
    assert front_matter(doc, page) == (
        "---\naliases:\n- Autre\n- Alt\ndescription: Résumé\njournal: '2026-12-04'\n---\n\n"
    )
