"""Person properties (#23): validation, export, and people named by an import matched to
the members of the workspace."""

from typing import Any
from uuid import UUID, uuid4

from pycrdt import Doc

from trameo.api.v1.pages import database_csv
from trameo.core.planned import PlannedColumn, PlannedPerson, PlannedValue
from trameo.documents.properties import PropertyDef, normalize_value, write_database
from trameo.documents.tree import NewItem, add_items
from trameo.transfer.model import Plan, PlannedItem
from trameo.transfer.notion import planned_column, planned_property
from trameo.transfer.people import Member, people_questions, resolve_people

ADA = UUID("0193a000-0000-7000-8000-000000000001")
BOB = UUID("0193a000-0000-7000-8000-000000000002")
HOMONYM = UUID("0193a000-0000-7000-8000-000000000003")
MEMBERS = [
    Member(ADA, "Ada Lovelace", "ada@example.org"),
    Member(BOB, "Bob", "bob@example.org"),
    Member(HOMONYM, "Bob", "other-bob@example.org"),
]


def test_values_are_account_ids() -> None:
    prop = PropertyDef("p", "Responsable", "person", "filled", "a0")
    assert normalize_value(prop, [str(ADA), "pas un id", str(ADA), 3]) == [str(ADA)]
    assert normalize_value(prop, []) is None
    assert normalize_value(prop, str(ADA)) is None


def test_people_matched_by_email_then_by_unique_name() -> None:
    plan = Plan("notion")
    item = PlannedItem(uuid4(), "page", "Tâche")
    item.properties = [
        PlannedValue(
            "Responsable",
            "person",
            [
                PlannedPerson(name="Autre nom", email="ADA@example.org"),
                PlannedPerson(name="ada lovelace"),
                PlannedPerson(name="Bob"),  # two members named Bob: not guessed
                PlannedPerson(source_id="AFFiNE u1"),
            ],
        ),
        PlannedValue("Relecteur", "person", [PlannedPerson(name="Inconnu")]),
    ]
    plan.items.append(item)
    resolve_people(plan, MEMBERS)
    values = {v.name: v.value for v in item.properties}
    assert values == {"Responsable": [str(ADA)], "Relecteur": None}
    assert plan.warnings == [
        "Property “Responsable”: people missing from the workspace, not kept: Bob, AFFiNE u1",
        "Property “Relecteur”: people missing from the workspace, not kept: Inconnu",
    ]


def _affine(*ids: str) -> Plan:
    plan = Plan("affine")
    for index, source in enumerate(ids):
        item = PlannedItem(uuid4(), "page", f"Ligne {index}")
        item.properties = [
            PlannedValue("Owner", "person", [PlannedPerson(source_id=f"AFFiNE {source}")])
        ]
        plan.items.append(item)
    return plan


def test_people_of_the_source_are_asked() -> None:
    # A lone AFFiNE account: asked all the same, the account importing proposed.
    plan = _affine("u1", "u1")
    [question] = people_questions(plan, MEMBERS, importer=BOB)
    assert (question.key, question.count, question.columns, question.suggested) == (
        "AFFiNE u1",
        2,
        ["Owner"],
        BOB,
    )
    # Several: none proposed; nor without an importer who is a member.
    plan = _affine("u1", "u2", "u2")
    assert [(q.key, q.count, q.suggested) for q in people_questions(plan, MEMBERS, BOB)] == [
        ("AFFiNE u2", 2, None),
        ("AFFiNE u1", 1, None),
    ]
    assert people_questions(_affine("u1"), MEMBERS, uuid4())[0].suggested is None
    # A person matched by e-mail or name is not asked; one matched by nobody is.
    notion = Plan("notion")
    item = PlannedItem(uuid4(), "page", "Tâche")
    item.properties = [
        PlannedValue(
            "Responsable",
            "person",
            [
                PlannedPerson(name="Ada", email="ada@example.org", source_id="n1"),
                PlannedPerson(name="Inconnu", email="x@example.org", source_id="n2"),
                PlannedPerson(name="Bob"),
            ],
        )
    ]
    notion.items.append(item)
    asked = people_questions(notion, MEMBERS, BOB)
    assert [(q.key, q.label, q.email) for q in asked] == [
        ("name:bob", "Bob", None),
        ("n2", "Inconnu", "x@example.org"),
    ]


def test_people_resolved_with_the_answers() -> None:
    plan = _affine("u1", "u2", "u3")
    resolve_people(plan, MEMBERS, {"AFFiNE u1": ADA, "AFFiNE u2": None})
    assert [i.properties[0].value for i in plan.items] == [[str(ADA)], None, None]
    assert plan.warnings == [
        "Property “Owner”: people missing from the workspace, not kept: AFFiNE u2, AFFiNE u3"
    ]


def test_notion_people() -> None:
    assert planned_column("Assigné", {"type": "people", "people": {}}) == PlannedColumn(
        "Assigné", "person"
    )
    prop = {
        "type": "people",
        "people": [
            {"object": "user", "id": "u1", "name": "Ada", "person": {"email": "ada@example.org"}},
            {"object": "user", "id": "b1", "name": "Robot", "type": "bot", "bot": {}},
        ],
    }
    assert planned_property("Assigné", prop, lambda _: None) == PlannedValue(
        "Assigné",
        "person",
        [
            PlannedPerson("Ada", "ada@example.org", "u1"),
            PlannedPerson("Robot", None, "b1"),
        ],
    )
    assert planned_property("Assigné", {"type": "people", "people": []}, lambda _: None) is None


def test_csv_gives_names() -> None:
    root: Doc[Any] = Doc()
    db: Doc[Any] = Doc()
    base, row = uuid4(), uuid4()
    add_items(
        root,
        [NewItem(base, "database", "Tâches"), NewItem(row, "page", "Écrire", parent_id=base)],
        None,
    )
    gone = "0193a000-0000-7000-8000-0000000000ff"
    write_database(
        db,
        [PlannedColumn("Responsable", "person")],
        [(row, [PlannedValue("Responsable", "person", [str(ADA), gone])])],
    )
    people = {str(ADA): "Ada Lovelace"}
    assert database_csv(root, db, base, people).splitlines() == [
        "Name,Responsable",
        'Écrire,"Ada Lovelace, Former member"',
    ]
