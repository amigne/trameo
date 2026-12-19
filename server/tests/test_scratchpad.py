"""Scratchpad notes (#413): read and projected from the root document, their owner
reminded every day once overdue, the lifetime preference, and filing to another
workspace."""

from datetime import date
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text

from tests.conftest import Account
from tests.test_reviews import _change
from trameo.api.review_reminders import ReviewReminders
from trameo.documents.tree import PAGES, read_tree
from trameo.identity.preferences import Preferences
from trameo.workspaces.service import root_doc_id


def _note(title: str, day: str, parent: str | None = None, **fields: Any) -> Map[Any]:
    return Map(
        {
            "kind": "page",
            "parent": parent,
            "order": "a0",
            "title": Text(title),
            "trashedAt": None,
            "createdAt": 1.0,
            "scratchpad": day,
        }
        | fields
    )


def test_read_tree_keeps_reminder_days() -> None:
    doc: Doc[Any] = Doc()
    with doc.transaction():
        pages = doc.get(PAGES, type=Map)
        pages[str(uuid4())] = _note("A", "2026-12-24")
        pages[str(uuid4())] = _note("B", "not a day")
    nodes = {n.title: n for n in read_tree(doc)}
    assert nodes["A"].scratchpad_at == date(2026, 12, 24)
    assert nodes["B"].scratchpad_at is None


def test_lifetime_preference_is_bounded() -> None:
    assert Preferences.of({}).scratchpad_days == 7
    assert Preferences.of({"scratchpad_days": 30}).scratchpad_days == 30
    assert Preferences.of({"scratchpad_days": 31}).scratchpad_days == 30
    assert Preferences.of({"scratchpad_days": 40}).scratchpad_days == 30
    assert Preferences.of({"scratchpad_days": 0}).scratchpad_days == 7
    assert Preferences.of({"scratchpad_days": True}).scratchpad_days == 7


@pytest.mark.db
async def test_lifetime_setting_refuses_more_than_30_days(
    client: httpx.AsyncClient, alice: Account
) -> None:
    refused = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"scratchpad_days": 31}}
    )
    assert refused.status_code == 422
    saved = await client.patch(
        "/api/v1/me", headers=alice.headers, json={"preferences": {"scratchpad_days": 14}}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["preferences"]["scratchpad_days"] == 14


@pytest.mark.db
async def test_overdue_notes_are_reminded_every_day(
    app: FastAPI, client: httpx.AsyncClient, alice: Account
) -> None:
    services = app.state.services
    due, later, trashed, nested, parent = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()

    def setup(doc: Doc[Any]) -> None:
        pages = doc.get(PAGES, type=Map)
        pages[str(due)] = _note("Idea", "2026-12-20")
        pages[str(later)] = _note("Later", "2027-01-10")
        pages[str(trashed)] = _note("Gone", "2026-12-01", trashedAt=5.0)
        pages[str(parent)] = Map({"kind": "folder", "parent": None, "order": "a1"})
        # Filed under a folder: no longer a note, whatever its entry says.
        pages[str(nested)] = _note("Filed", "2026-12-01", parent=str(parent))

    await _change(services, root_doc_id(UUID(alice.workspace_id)), setup)
    await services.projector.flush()
    first = ReviewReminders(services, today=lambda: date(2026, 12, 21))
    assert await first.remind_scratchpad() == 1
    assert await first.remind_scratchpad() == 0
    listed = (await client.get("/api/v1/notifications", headers=alice.headers)).json()
    assert [(n["title"], n["page_id"]) for n in listed["items"]] == [
        ("Scratchpad note “Idea” is waiting to be filed", str(due))
    ]
    # The next day, again.
    assert (
        await ReviewReminders(services, today=lambda: date(2026, 12, 22)).remind_scratchpad() == 1
    )
    # A later due date (#474): quiet until that day.
    await _change(
        services,
        root_doc_id(UUID(alice.workspace_id)),
        lambda doc: doc.get(PAGES, type=Map)[str(due)].__setitem__("scratchpad", "2027-01-05"),
    )
    await services.projector.flush()
    assert (
        await ReviewReminders(services, today=lambda: date(2026, 12, 23)).remind_scratchpad() == 0
    )


@pytest.mark.db
async def test_filing_to_another_workspace_makes_an_ordinary_page(
    app: FastAPI, client: httpx.AsyncClient, alice: Account
) -> None:
    services = app.state.services
    team = (
        await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "T"})
    ).json()
    note = uuid4()
    await _change(
        services,
        root_doc_id(UUID(alice.workspace_id)),
        lambda doc: doc.get(PAGES, type=Map).__setitem__(str(note), _note("Idea", "2026-12-20")),
    )
    await services.projector.flush()
    moved = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/transfers",
        headers=alice.headers,
        json={"page_ids": [str(note)], "destination_workspace_id": team["id"]},
    )
    assert moved.status_code == 200, moved.text
    copy = moved.json()["ids"][str(note)]
    root = await services.load_doc(root_doc_id(UUID(team["id"])))
    entry = root.get(PAGES, type=Map)[copy]
    assert "scratchpad" not in entry
    assert entry["createdAt"] > 1.0
