"""Rollup columns (#417, ADR 0055): a function over a column of the rows linked by a
relation (or a reverse relation), computed from the linked database, read-only."""

import json
import time
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map

from tests.conftest import Account
from trameo.api.v1.pages import database_csv
from trameo.core.planned import PlannedColumn, PlannedValue
from trameo.documents.formula import number_text
from trameo.documents.linked import load_linked
from trameo.documents.markdown_export import database_table, front_matter
from trameo.documents.properties import (
    LinkedColumns,
    PropertyWriter,
    database_columns,
    formula_results,
    page_values,
    read_properties,
    type_label,
    write_database,
)
from trameo.documents.rollup import RollupError, rollup_type, run_rollup
from trameo.documents.rows import RowError, stored_value, update_row
from trameo.documents.tree import NewItem, add_items

CASES = json.loads(
    (Path(__file__).parents[2] / "packages/workspace/src/rollup-cases.json").read_text("utf-8")
)


def _case_text(value: Any) -> list[str]:
    """Readable items, as the TypeScript test gives them."""
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, dict):
        return [value["start"]]
    if isinstance(value, int | float) and not isinstance(value, bool):
        return [number_text(float(value))]
    return [str(value)]


@pytest.mark.parametrize(
    "case", CASES["cases"], ids=lambda c: f"{c['fn']}-{c['type']}-{json.dumps(c.get('values'))}"
)
def test_shared_cases(case: dict[str, Any]) -> None:
    kind = rollup_type(case["fn"], case["type"])
    if "error" in case:
        assert kind == RollupError(case["error"])
        return
    assert isinstance(kind, str)
    result = run_rollup(case["fn"], case["type"], case.get("values", []), _case_text)
    assert result == case.get("value")
    assert type(result) is not float or not result.is_integer()


ANN, BOB = str(uuid4()), str(uuid4())
PEOPLE = {ANN: "Ann", BOB: "Bob"}


class World:
    """Database "Trips" (T) whose relation "Plan" links to the rows of "Activities" (A); A's
    relation "Trip" links back to T, shown in T as the reverse column "Activities"."""

    def __init__(self) -> None:
        self.root: Doc[Any] = Doc()
        self.t: Doc[Any] = Doc()
        self.a: Doc[Any] = Doc()
        self.t_id, self.a_id = uuid4(), uuid4()
        self.rome, self.oslo = uuid4(), uuid4()
        self.walk, self.museum, self.boat, self.gone = uuid4(), uuid4(), uuid4(), uuid4()
        add_items(
            self.root,
            [
                NewItem(self.t_id, "database", "Trips"),
                NewItem(self.rome, "page", "Rome", parent_id=self.t_id),
                NewItem(self.oslo, "page", "Oslo", parent_id=self.t_id),
                NewItem(self.a_id, "database", "Activities"),
                NewItem(self.walk, "page", "Walk", parent_id=self.a_id),
                NewItem(self.museum, "page", "Museum", parent_id=self.a_id),
                NewItem(self.boat, "page", "Boat", parent_id=self.a_id),
                NewItem(self.gone, "page", "Gone", parent_id=self.a_id),
            ],
            None,
        )
        rome, oslo = str(self.rome), str(self.oslo)
        write_database(
            self.a,
            [
                PlannedColumn("Cost", "number"),
                PlannedColumn("Kind", "select"),
                PlannedColumn("Who", "person"),
                PlannedColumn("Done", "checkbox"),
                PlannedColumn("When", "date"),
                PlannedColumn("Trip", "relation"),
                PlannedColumn("Half", "formula"),
            ],
            [
                (
                    self.walk,
                    [
                        PlannedValue("Cost", "number", 3),
                        PlannedValue("Kind", "select", "Nature"),
                        PlannedValue("Who", "person", [ANN]),
                        PlannedValue("Done", "checkbox", True),
                        PlannedValue("When", "date", {"start": "2027-05-11"}),
                        PlannedValue("Trip", "relation", [rome, oslo]),
                    ],
                ),
                (
                    self.museum,
                    [
                        PlannedValue("Cost", "number", 25),
                        PlannedValue("Kind", "select", "Culture"),
                        PlannedValue("Who", "person", [BOB]),
                        PlannedValue("Done", "checkbox", False),
                        PlannedValue("When", "date", {"start": "2027-05-13", "end": "2027-05-14"}),
                        PlannedValue("Trip", "relation", [rome]),
                    ],
                ),
                (
                    self.boat,
                    [
                        PlannedValue("Cost", "number", 40.5),
                        PlannedValue("Kind", "select", "Nature"),
                        PlannedValue("Who", "person", [ANN, str(uuid4())]),
                        PlannedValue("When", "date", {"start": "2027-05-20"}),
                        PlannedValue("Trip", "relation", [oslo]),
                    ],
                ),
                (
                    self.gone,
                    [
                        PlannedValue("Cost", "number", 100),
                        PlannedValue("Trip", "relation", [rome]),
                    ],
                ),
            ],
        )
        a_props = self.a.get("properties", type=Map)
        a_props[self.column(self.a, "Half")]["formula"] = 'prop("Cost") / 2'
        self.trip = self.column(self.a, "Trip")
        a_props[self.trip]["relationTo"] = str(self.t_id)
        write_database(
            self.t,
            [PlannedColumn("Plan", "relation")],
            [
                (
                    self.rome,
                    [
                        PlannedValue(
                            "Plan", "relation", [str(self.walk), str(self.museum), str(self.gone)]
                        )
                    ],
                ),
                (self.oslo, [PlannedValue("Plan", "relation", [str(self.boat)])]),
            ],
        )
        self.plan = self.column(self.t, "Plan")
        self.t.get("properties", type=Map)[self.plan]["relationTo"] = str(self.a_id)
        self.reverse = str(uuid4())
        self.t.get("properties", type=Map)[self.reverse] = Map(
            {
                "name": "Activities",
                "type": "reverseRelation",
                "order": "y",
                "source": str(self.a_id),
                "sourceProperty": self.trip,
            }
        )
        self.root.get("pages", type=Map)[str(self.gone)]["trashedAt"] = float(time.time() * 1000)
        self.order = 0

    @staticmethod
    def column(doc: Doc[Any], name: str) -> str:
        return next(p.id for p in read_properties(doc) if p.name == name)

    def rollup(self, name: str, relation: str | None, column: str | None, fn: str) -> str:
        """A rollup of T, after its other columns."""
        self.order += 1
        column_id = str(uuid4())
        entry: dict[str, Any] = {"name": name, "type": "rollup", "order": f"z{self.order:03d}"}
        if relation is not None and column is not None:
            entry |= {"rollupRelation": relation, "rollupColumn": column, "rollupFunction": fn}
        self.t.get("properties", type=Map)[column_id] = Map(entry)
        return column_id

    def of_a(self, name: str) -> str:
        return self.column(self.a, name)

    async def linked(self, people: dict[str, str] | None = None) -> LinkedColumns:
        docs = {str(self.t_id): self.t, str(self.a_id): self.a}

        async def load(doc_id: str) -> Doc[Any]:
            return docs[doc_id]

        return await load_linked(self.root, self.t_id, self.t, load, people or PEOPLE)

    async def values(self, row: UUID) -> dict[str, Any]:
        found = await self.linked()
        return {p.name: v for p, v in page_values(self.t, row, linked=found)}


async def test_values_over_a_relation() -> None:
    world = World()
    world.rollup("Total", world.plan, world.of_a("Cost"), "sum")
    world.rollup("Mean", world.plan, world.of_a("Cost"), "average")
    world.rollup("Kinds", world.plan, world.of_a("Kind"), "list")
    world.rollup("People", world.plan, world.of_a("Who"), "list")
    world.rollup("Trips", world.plan, world.of_a("Trip"), "list")
    world.rollup("Span", world.plan, world.of_a("When"), "range")
    world.rollup("Checked", world.plan, world.of_a("Done"), "percentChecked")
    world.rollup("Count", world.plan, world.of_a("Cost"), "count")
    world.rollup("Halves", world.plan, world.of_a("Half"), "sum")
    world.rollup("Latest", world.plan, world.of_a("When"), "max")
    rome = await world.values(world.rome)
    # The row in the trash ("Gone", 100) is left out.
    assert rome == {
        "Plan": [str(world.walk), str(world.museum), str(world.gone)],
        "Activities": [str(world.walk), str(world.museum)],
        "Total": 28,
        "Mean": 14,
        "Kinds": "Nature, Culture",
        "People": "Ann, Bob",
        "Trips": "Rome, Oslo, Rome",
        "Span": {"start": "2027-05-11", "end": "2027-05-14"},
        "Checked": 0.5,
        "Count": 2,
        "Halves": 14,
        "Latest": {"start": "2027-05-13"},
    }
    assert type(rome["Total"]) is int
    oslo = await world.values(world.oslo)
    assert oslo["Total"] == 40.5
    assert oslo["People"] == "Ann, Former member"
    assert oslo["Span"] == {"start": "2027-05-20"}
    assert oslo["Checked"] == 0
    found = await world.linked()
    types = {c.name: c.rollup_type for c in database_columns(world.t, found) if c.rollup_type}
    assert types == {
        "Total": "number",
        "Mean": "number",
        "Kinds": "text",
        "People": "text",
        "Trips": "text",
        "Span": "date",
        "Checked": "number",
        "Count": "number",
        "Halves": "number",
        "Latest": "date",
    }


async def test_values_over_a_reverse_relation() -> None:
    world = World()
    world.rollup("Count", world.reverse, world.of_a("Cost"), "count")
    world.rollup("Total", world.reverse, world.of_a("Cost"), "sum")
    rome, oslo = await world.values(world.rome), await world.values(world.oslo)
    # Rome: Walk and Museum ("Gone" is in the trash); Oslo: Walk and Boat.
    assert (rome["Count"], rome["Total"]) == (2, 28)
    assert (oslo["Count"], oslo["Total"]) == (2, 43.5)
    assert rome["Activities"] == [str(world.walk), str(world.museum)]


async def test_formulas_read_rollups() -> None:
    world = World()
    world.rollup("Total", world.plan, world.of_a("Cost"), "sum")
    world.rollup("Start", world.plan, world.of_a("When"), "min")
    world.rollup("Kinds", world.plan, world.of_a("Kind"), "list")
    for name, source in (
        ("Double", 'prop("Total") * 2'),
        ("Year", 'year(prop("Start"))'),
        ("Loud", 'upper(prop("Kinds"))'),
    ):
        world.t.get("properties", type=Map)[str(uuid4())] = Map(
            {"name": name, "type": "formula", "order": "zz" + name, "formula": source}
        )
    rome = await world.values(world.rome)
    assert (rome["Double"], rome["Year"], rome["Loud"]) == (56, 2027, "NATURE, CULTURE")
    # The same results as `formula_results` given the values directly.
    props = read_properties(world.t)
    total = world.column(world.t, "Total")
    double = world.column(world.t, "Double")
    assert formula_results(props, {total: 3})[double].value == 6
    assert rome["Start"] == {"start": "2027-05-11"}


async def test_a_linked_formula_past_a_limit_concerns_its_rows_only() -> None:
    """#1059: no value, never a partial one, for the rows that link to it."""
    world = World()
    note, long = str(uuid4()), str(uuid4())
    columns = world.a.get("properties", type=Map)
    columns[note] = Map({"name": "Note", "type": "text", "order": "z1"})
    copies = " + ".join(['prop("Note")'] * 60)
    columns[long] = Map(
        {"name": "Long", "type": "formula", "order": "z2", "formula": f"length({copies})"}
    )
    rows = world.a.get("pages", type=Map)
    rows[str(world.boat)][f"prop:{note}"] = "x" * 2000
    rows[str(world.walk)][f"prop:{note}"] = "x"
    world.rollup("Sum", world.plan, long, "sum")
    world.rollup("Count", world.plan, long, "count")
    world.t.get("properties", type=Map)[str(uuid4())] = Map(
        {"name": "More", "type": "formula", "order": "zz", "formula": 'prop("Sum") + 1'}
    )
    world.t.get("properties", type=Map)[str(uuid4())] = Map(
        {"name": "None", "type": "formula", "order": "zz", "formula": 'empty(prop("Sum"))'}
    )
    rome, oslo = await world.values(world.rome), await world.values(world.oslo)
    assert (rome["Sum"], rome["More"], rome["Count"], rome["None"]) == (60, 61, 2, False)
    assert oslo["Count"] == 1
    assert not {"Sum", "More", "None"} & set(oslo)


async def test_errors() -> None:
    world = World()
    text = str(uuid4())
    world.t.get("properties", type=Map)[text] = Map({"name": "Note", "type": "text", "order": "x"})
    any_page = str(uuid4())
    world.t.get("properties", type=Map)[any_page] = Map(
        {"name": "Links", "type": "relation", "order": "x2"}
    )
    # A rollup in A, and a formula reading it through another formula.
    a_props = world.a.get("properties", type=Map)
    a_props[str(uuid4())] = Map(
        {
            "name": "Inner",
            "type": "rollup",
            "order": "z1",
            "rollupRelation": world.trip,
            "rollupColumn": world.plan,
            "rollupFunction": "count",
        }
    )
    a_props[str(uuid4())] = Map(
        {"name": "Via", "type": "formula", "order": "z2", "formula": 'prop("inner") + 1'}
    )
    a_props[str(uuid4())] = Map(
        {"name": "Outer", "type": "formula", "order": "z3", "formula": 'prop(" VIA ") * 2'}
    )
    expected = {
        world.rollup("Gone relation", str(uuid4()), world.of_a("Cost"), "sum"): "relation",
        world.rollup("Not a relation", text, world.of_a("Cost"), "sum"): "relation",
        world.rollup("Any page", any_page, world.of_a("Cost"), "sum"): "relation",
        world.rollup("Gone column", world.plan, str(uuid4()), "sum"): "column",
        world.rollup("Sum of kinds", world.plan, world.of_a("Kind"), "sum"): "type",
        world.rollup("List of done", world.plan, world.of_a("Done"), "list"): "type",
        world.rollup("Of a rollup", world.plan, world.of_a("Inner"), "count"): "cycle",
        world.rollup("Of a formula", world.plan, world.of_a("Outer"), "count"): "cycle",
        world.rollup("Median", world.plan, world.of_a("Cost"), "median"): "function",
        world.rollup("Undefined", None, None, ""): "function",
    }
    found = await world.linked()
    columns = {c.id: c for c in database_columns(world.t, found)}
    for column_id, error in expected.items():
        assert columns[column_id].rollup_error == error, columns[column_id].name
        assert columns[column_id].rollup_type is None
    # No values for a column in error.
    assert set(found.values.get(str(world.rome), {})) == {world.reverse}
    assert {p.name for p, _ in page_values(world.t, world.rome, linked=found)} == {
        "Plan",
        "Activities",
    }


async def test_unloaded_database_is_omitted() -> None:
    world = World()
    total = world.rollup("Total", world.plan, world.of_a("Cost"), "sum")
    # Without the linked columns, no rollup is shown.
    assert total not in {c.id for c in database_columns(world.t)}
    # The linked database in the trash is not read: the rollup is not shown.
    world.root.get("pages", type=Map)[str(world.a_id)]["trashedAt"] = 1.0
    found = await world.linked()
    assert total not in {c.id for c in database_columns(world.t, found)}
    assert found.values == {}


def test_column_is_read_only() -> None:
    world = World()
    column_id = world.rollup("Total", world.plan, world.of_a("Cost"), "sum")
    column = next(p for p in read_properties(world.t) if p.id == column_id)
    assert (column.rollup_relation, column.rollup_function) == (world.plan, "sum")
    assert type_label("rollup") == "rollup"
    with pytest.raises(RowError, match="computed"):
        stored_value(PropertyWriter(world.t), column, 3, [])
    with pytest.raises(RowError, match="computed"):
        update_row(world.root, world.t, world.rome, None, {"Total": 3}, uuid4(), [])
    # An import never creates one.
    assert PropertyWriter(world.t).property("Sum", "rollup") is None


async def test_exports() -> None:
    world = World()
    world.rollup("Total", world.plan, world.of_a("Cost"), "sum")
    world.rollup("Span", world.plan, world.of_a("When"), "range")
    world.rollup("Kinds", world.plan, world.of_a("Kind"), "list")
    world.rollup("Broken", world.plan, world.of_a("Kind"), "sum")
    found = await world.linked()
    assert database_csv(world.root, world.t, world.t_id, PEOPLE, found).splitlines() == [
        "Name,Plan,Activities,Total,Span,Kinds,Broken",
        'Rome,"Walk, Museum","Walk, Museum",28,2027-05-11/2027-05-14,"Nature, Culture",',
        'Oslo,Boat,"Walk, Boat",40.5,2027-05-20,Nature,',
    ]
    table = database_table(world.root, world.t, world.t_id, lambda _: None, PEOPLE, found)
    assert table.splitlines() == [
        "| Name | Plan | Activities | Total | Span | Kinds | Broken |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        "| Rome | Walk, Museum | Walk, Museum | 28 | 2027-05-11/2027-05-14 | Nature, Culture |  |",
        "| Oslo | Boat | Walk, Boat | 40.5 | 2027-05-20 | Nature |  |",
    ]
    head = front_matter(world.root, world.oslo, PEOPLE, values=world.t, linked=found)
    assert "Total: 40.5\n" in head
    assert "Span: '2027-05-20'\n" in head
    assert "Kinds: Nature\n" in head
    assert "Broken" not in head


async def test_api_lists_values_and_refuses_writes(
    app: FastAPI, client: httpx.AsyncClient, admin: Account
) -> None:
    world = World()
    total = world.rollup("Total", world.plan, world.of_a("Cost"), "sum")
    broken = world.rollup("Broken", world.plan, world.of_a("Kind"), "sum")
    services = app.state.services
    await services.hub.apply_server_update(admin.root_doc_id, world.root.get_update())
    await services.hub.apply_server_update(str(world.a_id), world.a.get_update())
    await services.hub.apply_server_update(str(world.t_id), world.t.get_update())
    await services.projector.flush()
    url = f"/api/v1/databases/{world.t_id}"

    response = await client.get(url, headers=admin.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    columns = {c["id"]: c for c in body["columns"]}
    assert columns[total]["type"] == "rollup"
    assert columns[total]["computed"]
    assert (columns[total]["rollup_type"], columns[total]["rollup_error"]) == ("number", None)
    assert (columns[broken]["rollup_type"], columns[broken]["rollup_error"]) == (None, "type")
    assert columns[world.plan]["rollup_type"] is None
    rows = {r["title"]: r["values"] for r in body["rows"]}
    assert rows["Rome"][total] == 28
    assert rows["Oslo"][total] == 40.5
    assert broken not in rows["Rome"]

    for key in (total, "Total"):
        response = await client.patch(
            f"{url}/rows/{world.rome}", json={"values": {key: 3}}, headers=admin.headers
        )
        assert response.status_code == 422, response.text
        assert "computed" in response.json()["detail"]

    # A row read alone carries its rollups too.
    response = await client.patch(
        f"{url}/rows/{world.rome}", json={"title": "Roma"}, headers=admin.headers
    )
    assert response.status_code == 200, response.text
    assert response.json()["values"][total] == 28

    response = await client.get(f"/api/v1/pages/{world.t_id}/csv", headers=admin.headers)
    assert response.status_code == 200, response.text
    assert response.text.lstrip("﻿").splitlines()[1] == ('Roma,"Walk, Museum","Walk, Museum",28,')
