"""Databases API (#17, ADR 0023): read a database, add, change and trash rows."""

from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text

from tests.conftest import Account
from trameo.core.planned import PlannedColumn, PlannedValue
from trameo.documents.properties import read_properties, write_database
from trameo.documents.tree import NewItem, add_items


async def _database(app: FastAPI, admin: Account) -> tuple[str, str]:
    """A database with one row "Dune" (Statut, Pages, Auteurs, Créé par; Statut required)."""
    services = app.state.services
    base, row = uuid4(), uuid4()
    root: Doc[Any] = Doc()
    add_items(
        root,
        [NewItem(base, "database", "Livres"), NewItem(row, "page", "Dune", parent_id=base)],
        None,
    )
    await services.hub.apply_server_update(admin.root_doc_id, root.get_update())
    db: Doc[Any] = Doc()
    write_database(
        db,
        [
            PlannedColumn("Statut", "select", (("À lire", "gray"),)),
            PlannedColumn("Pages", "number"),
            PlannedColumn("Auteurs", "person"),
            PlannedColumn("Créé par", "createdBy"),
        ],
        [(row, [PlannedValue("Statut", "select", "À lire"), PlannedValue("Pages", "number", 412)])],
    )
    statut = next(p for p in read_properties(db) if p.name == "Statut")
    db.get("properties", type=Map)[statut.id]["required"] = True
    await services.hub.apply_server_update(str(base), db.get_update())
    await services.projector.flush()
    return str(base), str(row)


def _columns(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["name"]: c for c in body["columns"]}


async def test_read_add_change_and_trash_rows(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    base, dune = await _database(app, admin)
    url = f"/api/v1/databases/{base}"

    response = await client.get(url, headers=admin.headers)
    assert response.status_code == 200, response.text
    body = response.json()
    columns = _columns(body)
    assert body["title"] == "Livres"
    assert [c["name"] for c in body["columns"]] == ["Statut", "Pages", "Auteurs", "Créé par"]
    assert columns["Statut"]["required"]
    assert not columns["Statut"]["computed"]
    assert columns["Créé par"]["computed"]
    [row] = body["rows"]
    assert row["id"] == dune
    assert row["title"] == "Dune"
    to_read = columns["Statut"]["options"][0]["id"]
    assert row["values"] == {columns["Statut"]["id"]: to_read, columns["Pages"]["id"]: 412}

    # A new row: columns by name, a new option by name, a member by id; stamped.
    response = await client.post(
        f"{url}/rows",
        json={
            "title": "Hypérion",
            "values": {"statut": "En cours", "Pages": 482, "Auteurs": [admin.user_id]},
        },
        headers=admin.headers,
    )
    assert response.status_code == 201, response.text
    added = response.json()
    assert added["title"] == "Hypérion"
    assert added["created_by"] == admin.user_id
    assert added["values"][columns["Créé par"]["id"]] == [admin.user_id]
    assert added["values"][columns["Auteurs"]["id"]] == [admin.user_id]
    body = (await client.get(url, headers=admin.headers)).json()
    assert [r["title"] for r in body["rows"]] == ["Dune", "Hypérion"]
    options = _columns(body)["Statut"]["options"]
    assert [o["name"] for o in options] == ["À lire", "En cours"]

    # Refused values: nothing written.
    for values, message, code in [
        ({"Pages": 3}, "Missing required value", "required_missing"),
        ({"Statut": "À lire", "Inconnue": 1}, "Unknown column", "unknown_column"),
        ({"Statut": "À lire", "Créé par": [admin.user_id]}, "computed", "row_invalid"),
        ({"Statut": "À lire", "Auteurs": [alice.user_id]}, "not members", "row_invalid"),
        ({"Statut": "À lire", "Pages": "beaucoup"}, "number", "row_invalid"),
    ]:
        response = await client.post(
            f"{url}/rows", json={"title": "x", "values": values}, headers=admin.headers
        )
        assert response.status_code == 422, (values, response.text)
        assert message in response.json()["detail"]
        assert response.json()["code"] == code
    assert len((await client.get(url, headers=admin.headers)).json()["rows"]) == 2

    # Change: title and one value; null empties; other cells kept; stamped.
    response = await client.patch(
        f"{url}/rows/{dune}",
        json={"title": "Dune (1965)", "values": {"Pages": None}},
        headers=admin.headers,
    )
    assert response.status_code == 200, response.text
    changed = response.json()
    assert changed["title"] == "Dune (1965)"
    assert changed["values"] == {columns["Statut"]["id"]: to_read}
    assert changed["edited_by"] == admin.user_id
    assert changed["edited_at"] is not None
    response = await client.patch(
        f"{url}/rows/{dune}", json={"values": {"Statut": None}}, headers=admin.headers
    )
    assert response.status_code == 422

    # Trash.
    response = await client.delete(f"{url}/rows/{dune}", headers=admin.headers)
    assert response.status_code == 204
    body = (await client.get(url, headers=admin.headers)).json()
    assert [r["title"] for r in body["rows"]] == ["Hypérion"]
    assert (await client.delete(f"{url}/rows/{dune}", headers=admin.headers)).status_code == 404

    # Another account sees nothing; a page is not a database.
    assert (await client.get(url, headers=alice.headers)).status_code == 404
    response = await client.post(f"{url}/rows", json={}, headers=alice.headers)
    assert response.status_code == 404
    response = await client.get(f"/api/v1/databases/{dune}", headers=admin.headers)
    assert response.status_code == 404


async def test_api_writes_reach_the_documents(
    app: FastAPI, client: httpx.AsyncClient, admin: Account
) -> None:
    base, _ = await _database(app, admin)
    response = await client.post(
        f"/api/v1/databases/{base}/rows",
        json={"title": "Fondation", "values": {"Statut": "À lire"}},
        headers=admin.headers,
    )
    row = response.json()["id"]
    store = app.state.services.store
    root = (await store.load(admin.root_doc_id)).doc
    entry = root.get("pages", type=Map)[row]
    assert entry["parent"] == base
    assert isinstance(entry["title"], Text)
    assert str(entry["title"]) == "Fondation"
    db = (await store.load(base)).doc
    assert row in db.get("pages", type=Map)


@pytest.mark.parametrize(
    "ms", [1e300, -1e300, float("inf"), float("nan"), -1.0, 253_402_300_800_000.0]
)
def test_an_impossible_date_of_a_row_is_left_out(ms: float) -> None:
    """The dates of a row are written by devices: one out of range does not fail the rows."""
    from trameo.api.v1.databases import _time

    assert _time(ms) is None


def test_the_dates_of_a_row() -> None:
    from trameo.api.v1.databases import _time

    assert _time(None) is None
    assert _time(0.0) is not None
    assert _time(253_402_300_799_999.0) is not None
