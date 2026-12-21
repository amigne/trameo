"""Reverse relation columns (#416, ADR 0054): computed from the source database, read-only,
shown only while their relation still targets the database."""

import time
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map

from tests.conftest import Account
from trameo.api.v1.pages import database_csv
from trameo.core.planned import PlannedColumn, PlannedValue
from trameo.documents.linked import load_linked
from trameo.documents.markdown_export import database_table, front_matter
from trameo.documents.properties import (
    PropertyDef,
    PropertyWriter,
    database_columns,
    page_values,
    read_properties,
    readable_value,
    type_label,
    write_database,
)
from trameo.documents.reverse import reverse_columns, reverse_sources
from trameo.documents.rows import RowError, read_row, stored_value, update_row
from trameo.documents.tree import NewItem, add_items, read_tree


class World:
    """Database "Activités" (A) whose relation "Voyage" links to the rows of "Voyages" (B),
    shown in B by a reverse column."""

    def __init__(self) -> None:
        self.root: Doc[Any] = Doc()
        self.a: Doc[Any] = Doc()
        self.b: Doc[Any] = Doc()
        self.a_id, self.b_id = uuid4(), uuid4()
        self.rome, self.oslo = uuid4(), uuid4()
        self.walk, self.museum, self.boat, self.gone = uuid4(), uuid4(), uuid4(), uuid4()
        add_items(
            self.root,
            [
                NewItem(self.a_id, "database", "Activités"),
                NewItem(self.walk, "page", "Balade", parent_id=self.a_id),
                NewItem(self.museum, "page", "Musée", parent_id=self.a_id),
                NewItem(self.boat, "page", "Bateau", parent_id=self.a_id),
                NewItem(self.gone, "page", "Supprimée", parent_id=self.a_id),
                NewItem(self.b_id, "database", "Voyages"),
                NewItem(self.rome, "page", "Rome", parent_id=self.b_id),
                NewItem(self.oslo, "page", "Oslo", parent_id=self.b_id),
            ],
            None,
        )
        rome, oslo = str(self.rome), str(self.oslo)
        write_database(
            self.a,
            [PlannedColumn("Voyage", "relation"), PlannedColumn("Note", "number")],
            [
                (self.walk, [PlannedValue("Voyage", "relation", [rome, oslo, rome])]),
                (self.museum, [PlannedValue("Voyage", "relation", [rome])]),
                (self.boat, [PlannedValue("Voyage", "relation", [oslo])]),
                (self.gone, [PlannedValue("Voyage", "relation", [rome])]),
            ],
        )
        self.relation = self.column(self.a, "Voyage")
        self.a.get("properties", type=Map)[self.relation]["relationTo"] = str(self.b_id)
        write_database(
            self.b,
            [PlannedColumn("Pays", "text")],
            [(self.rome, [PlannedValue("Pays", "text", "Italie")])],
        )
        self.reverse = self.show(self.relation, "Activités")
        self.trash(self.gone)

    @staticmethod
    def column(doc: Doc[Any], name: str) -> str:
        return next(p.id for p in read_properties(doc) if p.name == name)

    def show(self, relation: str, name: str) -> str:
        column = str(uuid4())
        self.b.get("properties", type=Map)[column] = Map(
            {
                "name": name,
                "type": "reverseRelation",
                "order": "z" + column,
                "createdAt": 1.0,
                "source": str(self.a_id),
                "sourceProperty": relation,
            }
        )
        return column

    def trash(self, item: UUID) -> None:
        self.root.get("pages", type=Map)[str(item)]["trashedAt"] = float(time.time() * 1000)

    def columns(self) -> Any:
        return reverse_columns(self.root, self.b_id, self.b, {self.a_id: self.a})

    def row(self, row_id: UUID) -> Any:
        return next(n for n in read_tree(self.root) if n.id == row_id)


def test_values_list_the_linking_rows() -> None:
    world = World()
    assert reverse_sources(world.root, world.b) == [world.a_id]
    found = world.columns()
    assert found.names == {world.reverse: "Activités"}
    # Tree order, deduplicated, the trashed row left out.
    assert found.values == {
        str(world.rome): {world.reverse: [str(world.walk), str(world.museum)]},
        str(world.oslo): {world.reverse: [str(world.walk), str(world.boat)]},
    }
    row = read_row(world.root, world.b, world.row(world.rome), found)
    assert row.values[world.reverse] == [str(world.walk), str(world.museum)]
    # Without the reverse columns given, the column is not shown.
    assert world.reverse not in read_row(world.root, world.b, world.row(world.rome)).values
    assert [c.name for c in database_columns(world.b)] == ["Pays"]
    [*_, column] = database_columns(world.b, found)
    assert (column.type, column.source, column.source_property) == (
        "reverseRelation",
        str(world.a_id),
        world.relation,
    )


def test_invalid_columns_are_hidden() -> None:
    def hidden(world: World) -> None:
        found = world.columns()
        assert found.names == {}
        assert found.values == {}
        assert [c.name for c in database_columns(world.b, found)] == ["Pays"]

    world = World()
    del world.a.get("properties", type=Map)[world.relation]
    hidden(world)

    world = World()
    world.a.get("properties", type=Map)[world.relation]["relationTo"] = str(uuid4())
    hidden(world)

    world = World()
    del world.a.get("properties", type=Map)[world.relation]["relationTo"]
    hidden(world)

    world = World()
    world.a.get("properties", type=Map)[world.relation]["type"] = "text"
    hidden(world)

    world = World()
    world.trash(world.a_id)
    assert reverse_sources(world.root, world.b) == []
    hidden(world)

    # A source under a trashed folder is in the trash too.
    world = World()
    folder = uuid4()
    add_items(world.root, [NewItem(folder, "folder", "Archives")], None)
    world.root.get("pages", type=Map)[str(world.a_id)]["parent"] = str(folder)
    world.trash(folder)
    hidden(world)

    # A source not loaded, or not a database of the tree.
    world = World()
    assert reverse_columns(world.root, world.b_id, world.b, {}).names == {}
    world.root.get("pages", type=Map)[str(world.a_id)]["kind"] = "page"
    hidden(world)


def test_names_follow_the_source() -> None:
    world = World()
    title = world.root.get("pages", type=Map)[str(world.a_id)]["title"]
    title.insert(len(title), " 2026")
    assert world.columns().names == {world.reverse: "Activités 2026"}

    # Two relations of A shown in B: the relation's name too.
    second = str(uuid4())
    world.a.get("properties", type=Map)[second] = Map(
        {"name": "Retour", "type": "relation", "order": "b", "relationTo": str(world.b_id)}
    )
    other = world.show(second, "Activités")
    assert world.columns().names == {
        world.reverse: "Activités 2026 (Voyage)",
        other: "Activités 2026 (Retour)",
    }

    # No title: the stored name.
    del title[:]
    assert world.columns().names == {world.reverse: "Activités", other: "Activités"}


async def test_load_linked_reads_the_sources() -> None:
    world = World()
    loaded: list[str] = []

    async def load(doc_id: str) -> Doc[Any]:
        loaded.append(doc_id)
        return world.a

    found = await load_linked(world.root, world.b_id, world.b, load)
    assert loaded == [str(world.a_id)]
    assert found.names == {world.reverse: "Activités"}

    # A relation of a database to its own rows reuses its document.
    world.a.get("properties", type=Map)[world.relation]["relationTo"] = str(world.a_id)
    column = str(uuid4())
    world.a.get("properties", type=Map)[column] = Map(
        {
            "name": "Liée",
            "type": "reverseRelation",
            "order": "z",
            "source": str(world.a_id),
            "sourceProperty": world.relation,
        }
    )
    loaded.clear()
    found = await load_linked(world.root, world.a_id, world.a, load)
    assert loaded == []
    assert found.names == {column: "Activités"}
    assert found.values == {}


def test_column_is_read_only() -> None:
    world = World()
    column = next(p for p in read_properties(world.b) if p.type == "reverseRelation")
    assert column.required is False
    assert type_label("reverseRelation") == "reverse relation"
    with pytest.raises(RowError, match="computed"):
        stored_value(PropertyWriter(world.b), column, [str(world.walk)], [])
    with pytest.raises(RowError, match="computed"):
        update_row(world.root, world.b, world.rome, None, {world.reverse: []}, uuid4(), [])
    # An import never creates one.
    assert PropertyWriter(world.b).property("Liens", "reverseRelation") is None


def test_formula_and_readable_values_use_titles() -> None:
    world = World()
    world.b.get("properties", type=Map)[str(uuid4())] = Map(
        {
            "name": "Résumé",
            "type": "formula",
            "order": "zz",
            "formula": 'prop("Activités")',
        }
    )
    found = world.columns()
    titles = {str(world.walk): "Balade", str(world.museum): "Musée"}
    values = {p.name: v for p, v in page_values(world.b, world.rome, titles=titles, linked=found)}
    assert values["Résumé"] == "Balade, Musée"
    prop = PropertyDef("r", "Activités", "reverseRelation", "filled", "a")
    assert readable_value(prop, [str(world.walk), str(uuid4())], titles=titles) == ["Balade"]


def test_exports_give_titles() -> None:
    world = World()
    found = world.columns()
    assert database_csv(world.root, world.b, world.b_id, linked=found).splitlines() == [
        "Name,Pays,Activités",
        'Rome,Italie,"Balade, Musée"',
        'Oslo,,"Balade, Bateau"',
    ]
    # Without the reverse columns, the column is not exported.
    assert database_csv(world.root, world.b, world.b_id).splitlines()[0] == "Name,Pays"
    table = database_table(world.root, world.b, world.b_id, lambda _: None, linked=found)
    assert table.splitlines() == [
        "| Name | Pays | Activités |",
        "| --- | --- | --- |",
        "| Rome | Italie | Balade, Musée |",
        "| Oslo |  | Balade, Bateau |",
    ]
    head = front_matter(world.root, world.rome, values=world.b, linked=found)
    assert head == "---\nPays: Italie\nActivités:\n- Balade\n- Musée\n---\n\n"
    # An invalid column is not exported.
    world.trash(world.a_id)
    gone = world.columns()
    assert "Activités" not in front_matter(world.root, world.rome, values=world.b, linked=gone)


async def test_api_lists_and_refuses_the_column(
    app: FastAPI, client: httpx.AsyncClient, admin: Account
) -> None:
    world = World()
    services = app.state.services
    await services.hub.apply_server_update(admin.root_doc_id, world.root.get_update())
    await services.hub.apply_server_update(str(world.a_id), world.a.get_update())
    await services.hub.apply_server_update(str(world.b_id), world.b.get_update())
    await services.projector.flush()
    url = f"/api/v1/databases/{world.b_id}"

    response = await client.get(url, headers=admin.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    column = next(c for c in body["columns"] if c["id"] == world.reverse)
    assert column["name"] == "Activités"
    assert column["type"] == "reverseRelation"
    assert column["computed"]
    rows = {r["title"]: r["values"] for r in body["rows"]}
    assert rows["Rome"][world.reverse] == [str(world.walk), str(world.museum)]
    assert rows["Oslo"][world.reverse] == [str(world.walk), str(world.boat)]

    for key in (world.reverse, "Activités"):
        response = await client.patch(
            f"{url}/rows/{world.rome}",
            json={"values": {key: [str(world.boat)]}},
            headers=admin.headers,
        )
        assert response.status_code == 422, response.text
        assert "computed" in response.json()["detail"]

    # A row read alone carries its reverse values too.
    response = await client.patch(
        f"{url}/rows/{world.rome}", json={"title": "Roma"}, headers=admin.headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["values"][world.reverse] == [str(world.walk), str(world.museum)]

    response = await client.get(f"/api/v1/pages/{world.b_id}/csv", headers=admin.headers)
    assert response.status_code == 200, response.text
    assert response.text.lstrip("\ufeff").splitlines()[:2] == [
        "Name,Pays,Activités",
        'Roma,Italie,"Balade, Musée"',
    ]

    # The relation retargeted: the column disappears.
    change: Doc[Any] = Doc()
    change.apply_update((await services.store.load(str(world.a_id))).doc.get_update())
    before = change.get_state()
    change.get("properties", type=Map)[world.relation]["relationTo"] = str(uuid4())
    await services.hub.apply_server_update(str(world.a_id), change.get_update(before))
    await services.projector.flush()
    body = (await client.get(url, headers=admin.headers)).json()
    assert [c["name"] for c in body["columns"]] == ["Pays"]
    assert all(world.reverse not in r["values"] for r in body["rows"])
