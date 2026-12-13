"""Review dates (#113): read from the root document, projected, and their reviewers
reminded once per review day."""

from datetime import date
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text

from tests.conftest import Account, MakeAccount
from trameo.api.review_reminders import ReviewReminders
from trameo.documents.tree import PAGES, read_tree
from trameo.workspaces.service import root_doc_id


def test_read_tree_keeps_review_dates() -> None:
    doc: Doc[Any] = Doc()
    pages = doc.get(PAGES, type=Map)
    owner = uuid4()
    with doc.transaction():
        pages[str(uuid4())] = Map(
            {"title": Text("A"), "reviewAt": "2026-12-01", "reviewOwner": str(owner)}
        )
        pages[str(uuid4())] = Map({"title": Text("B"), "reviewAt": "2026-13-45"})
    nodes = {n.title: n for n in read_tree(doc)}
    assert (nodes["A"].review_at, nodes["A"].review_owner) == (date(2026, 12, 1), owner)
    assert (nodes["B"].review_at, nodes["B"].review_owner) == (None, None)


async def _change(services: Any, doc_id: str, change: Any) -> None:
    source = await services.load_doc(doc_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    before = doc.get_state()
    with doc.transaction():
        change(doc)
    await services.hub.apply_server_update(doc_id, doc.get_update(before), None)


@pytest.mark.db
async def test_reviewers_are_reminded_once(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    services = app.state.services
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "R"})
    workspace_id = UUID(made.json()["id"])
    editor = await make_account(str(workspace_id), "editor")
    elsewhere = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "E"})
    outsider = await make_account(elsewhere.json()["id"], "editor")
    due, later, trashed, foreign = uuid4(), uuid4(), uuid4(), uuid4()

    def setup(doc: Doc[Any]) -> None:
        pages = doc.get(PAGES, type=Map)
        for page_id, title, at, owner, trashed_at in (
            (due, "Policy", "2026-12-10", editor.user_id, None),
            (later, "Roadmap", "2027-01-10", editor.user_id, None),
            (trashed, "Old", "2026-12-01", editor.user_id, 1.0),
            (foreign, "Secret", "2026-12-01", outsider.user_id, None),
        ):
            pages[str(page_id)] = Map(
                {
                    "kind": "page",
                    "parent": None,
                    "order": "a0",
                    "title": Text(title),
                    "trashedAt": trashed_at,
                    "reviewAt": at,
                    "reviewOwner": owner,
                }
            )

    await _change(services, root_doc_id(workspace_id), setup)
    await services.projector.flush()
    reminders = ReviewReminders(services, today=lambda: date(2026, 12, 13))
    assert await reminders.remind() == 1
    assert await reminders.remind() == 0
    listed = (await client.get("/api/v1/notifications", headers=editor.headers)).json()
    assert [(n["title"], n["page_id"]) for n in listed["items"]] == [
        ("“Policy” is due for review", str(due))
    ]
    other = (await client.get("/api/v1/notifications", headers=outsider.headers)).json()
    assert other["items"] == []

    # Reviewed: due again in a month, reminded again then.
    await _change(
        services,
        root_doc_id(workspace_id),
        lambda doc: doc.get(PAGES, type=Map)[str(due)].__setitem__("reviewAt", "2027-01-12"),
    )
    await services.projector.flush()
    assert await reminders.remind() == 0
    assert await ReviewReminders(services, today=lambda: date(2027, 1, 12)).remind() == 2
