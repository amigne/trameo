"""Collections (ADR 0020, #25): AFFiNE collections in the plan, written in the root
document by the import."""

from pathlib import Path
from typing import Any
from uuid import uuid4

from pycrdt import Array, Doc, Map

from trameo.core.planned import PlannedCollection, PlannedRule, PlannedValue
from trameo.documents import read_tags
from trameo.documents.properties import read_properties
from trameo.documents.tree import NewItem, add_items
from trameo.transfer.affine_backup import Backup, collection_rules

from .test_import_affine_backup import SPACE, page_doc, write_backup

TAGS = {"t1": "projet", "t2": "urgent"}
CUSTOMS = {"p1": ("Budget", "number"), "p2": ("Validé", "checkbox"), "p3": ("Lien", "url")}


def _f(key: str, method: str, value: str | None = None, kind: str = "system") -> dict[str, Any]:
    return {"type": kind, "key": key, "method": method, "value": value}


def test_rules() -> None:
    warnings: list[str] = []
    rules, match = collection_rules(
        [
            _f("tags", "include-all", "t1,t2"),
            _f("tags", "not-include-any-of", "t2"),
            _f("createdAt", "between", "2026-01-01,2026-06-30"),
            _f("title", "match", "plan"),
            _f("p1", "≥", "10", "property"),
            _f("p2", "is-not", "true", "property"),
            _f("p3", "is", "x", "property"),
            _f("favorite", "is", "true"),
            _f("tags", "include-any-of", "t1,t2"),
            _f("updatedAt", "last-7-days"),
        ],
        TAGS,
        CUSTOMS,
        warnings.append,
    )
    assert match == "all"
    assert rules == [
        PlannedRule("tags", "contains", "projet"),
        PlannedRule("tags", "contains", "urgent"),
        PlannedRule("tags", "notContains", "urgent"),
        PlannedRule("createdAt", "after", "2026-01-01"),
        PlannedRule("createdAt", "before", "2026-06-30"),
        PlannedRule("title", "contains", "plan"),
        PlannedRule("Budget", "gte", 10.0, "number"),
        PlannedRule("Validé", "unchecked", None, "checkbox"),
    ]
    assert warnings == [
        "règle « Lien is » non reprise",
        "règle « favorite is » non reprise",
        "règle sur les tags « include-any-of » non reprise",
        "règle « updatedAt last-7-days » non reprise",
    ]
    # A single "any of" filter: the collection matches any rule.
    rules, match = collection_rules([_f("tags", "include-any-of", "t1,t2")], TAGS, {}, print)
    assert (match, [r.value for r in rules]) == ("any", ["projet", "urgent"])


def test_backup_collections(tmp_path: Path) -> None:
    root = Doc()
    meta = root.get("meta", type=Map)
    meta["name"] = "Espace"
    meta["pages"] = Array(
        [
            Map({"id": i, "title": t, "createDate": 1.0, "tags": Array([])})
            for i, t in [("a", "A"), ("b", "B")]
        ]
    )
    options = [Map({"id": i, "value": v, "color": "blue"}) for i, v in TAGS.items()]
    meta["properties"] = Map({"tags": Map({"options": Array(options)})})
    setting = root.get("setting", type=Map)
    setting["collections"] = Array(
        [
            Map(
                {
                    "id": "c1",
                    "name": "Projets",
                    "rules": Map({"filters": Array([Map(_f("tags", "include-all", "t1"))])}),
                    "allowList": Array(["b", "inconnu"]),
                }
            )
        ]
    )
    path = write_backup(
        tmp_path / "C.affine",
        {SPACE: root.get_update(), "a": page_doc("A"), "b": page_doc("B")},
        {},
    )
    backup = Backup(path)
    try:
        plan, _ = backup.plan(None)
    finally:
        backup.close()
    b = next(i for i in plan.items if i.title == "B")
    assert plan.collections == [
        PlannedCollection("Projets", [PlannedRule("tags", "contains", "projet")], "all", [b.id])
    ]


def test_collections_written_in_the_root_document() -> None:
    doc: Doc[Any] = Doc()
    page = uuid4()
    add_items(
        doc,
        [NewItem(page, "page", "Plan", properties=(PlannedValue("Budget", "number", 5),))],
        None,
        collections=[
            PlannedCollection(
                "Projets",
                [
                    PlannedRule("tags", "contains", "projet"),
                    PlannedRule("Budget", "gte", 10.0, "number"),
                    PlannedRule("createdAt", "after", "2026-01-01"),
                ],
                "any",
                [page],
            )
        ],
    )
    tag = next(t for t in read_tags(doc).tags if t.name == "projet")
    budget = next(p for p in read_properties(doc) if p.name == "Budget")
    (entry,) = list(doc.get("collections", type=Map).values())
    assert entry["name"] == "Projets"
    assert entry["match"] == "any"
    assert entry["rules"] == [
        {"op": "contains", "property": "tags", "value": str(tag.id)},
        {"op": "gte", "property": budget.id, "value": 10.0},
        {"op": "after", "property": "createdAt", "value": "2026-01-01"},
    ]
    assert dict(entry["pages"]) == {str(page): True}
