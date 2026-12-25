"""Updates only a forged client sends, and trees the interface never writes."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Map, Text

from tests.conftest import Account
from trameo.api.bootstrap import prepare_instance
from trameo.api.time_triggers import TimeTriggers
from trameo.automations.schedules import ScheduleError, date_moment, latest_occurrence, zone_of
from trameo.comments.document import COMMENTS, THREADS, plain_text, read_threads, review, whole
from trameo.documents.automation_ops import OperationError, move_page
from trameo.documents.tree import MAX_INSTANT, NewItem, add_items, read_tags, read_tree

ME, VICTIM = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"


def _comment(author: str, text: str) -> dict[str, Any]:
    paragraph = {"type": "paragraph", "content": [{"type": "text", "text": text}]}
    body = {"type": "doc", "content": [paragraph]}
    return {"thread": "t", "author": author, "createdAt": 1.0, "body": body}


def _step(doc: Doc[Any], change: Callable[[], object]) -> bytes:
    before = doc.get_state()
    change()
    return doc.get_update(before)


def _copy(doc: Doc[Any]) -> Doc[Any]:
    copy: Doc[Any] = Doc()
    copy.apply_update(doc.get_update())
    return copy


def _shown(doc: Doc[Any]) -> dict[str, tuple[str, str]]:
    return {c.id: (c.author, plain_text(c.body)) for t in read_threads(doc) for c in t.comments}


def _write(doc: Doc[Any], key: str, author: str, text: str) -> bytes:
    comments = doc.get(COMMENTS, type=Map)
    return _step(doc, lambda: comments.__setitem__(key, _comment(author, text)))


def test_a_change_waiting_for_another_is_not_kept_unchecked() -> None:
    room: Doc[Any] = Doc()
    room.get(THREADS, type=Map)["t"] = {"createdAt": 1.0, "createdBy": VICTIM}
    room.get(COMMENTS, type=Map)["c"] = _comment(VICTIM, "genuine")
    # The second change replaces the first, and is sent before it.
    first = _copy(room)
    dependency = _write(first, "mine", ME, "ok")
    second = _copy(first)
    forged = _write(second, "mine", VICTIM, "forged")
    for update in (forged, dependency):
        reason, checked = review(room, update, ME, False)
        assert reason is None
        room.apply_update(checked)
    assert _shown(room) == {"c": (VICTIM, "genuine"), "mine": (ME, "ok")}
    # Sent again now that it takes effect, it is refused.
    assert review(room, forged, ME, False)[0] is not None

    # Kept by an earlier version: dropped when the document is loaded.
    old: Doc[Any] = Doc()
    old.get(THREADS, type=Map)["t"] = {"createdAt": 1.0, "createdBy": VICTIM}
    first = _copy(old)
    dependency = _write(first, "mine", ME, "ok")
    second = _copy(first)
    old.apply_update(_write(second, "mine", VICTIM, "forged"))
    old = whole(old)
    old.apply_update(review(old, dependency, ME, False)[1])
    assert _shown(old) == {"mine": (ME, "ok")}


def test_an_honest_comment_is_applied_entirely() -> None:
    room: Doc[Any] = Doc()
    device = _copy(room)
    threads = device.get(THREADS, type=Map)
    updates = [
        _step(device, lambda: threads.__setitem__("t", {"createdAt": 1.0, "createdBy": ME})),
        _write(device, "a", ME, "one"),
        _write(device, "a", ME, "two"),
        _step(device, lambda: device.get(COMMENTS, type=Map).__delitem__("a")),
        _write(device, "b", ME, "three"),
    ]
    for update in updates:
        reason, checked = review(room, update, ME, False)
        assert reason is None
        room.apply_update(checked)
    assert _shown(room) == _shown(device) == {"b": (ME, "three")}
    assert room.get_state() == device.get_state()


def _hostile_tree(root: Doc[Any]) -> UUID:
    page = uuid4()
    pages = root.get("pages", type=Map)
    for key, trashed in ((str(page), 1e18), (str(uuid4()), float("nan")), (str(uuid4()), -1e300)):
        pages[key] = Map({"title": Text("a\x00b"), "order": "a\x00", "trashedAt": trashed})
        pages[key]["icon"] = "\x00"
        pages[key]["kind"] = "\x00"
    pages[str(page).upper()] = Map({"title": Text("twin"), "order": "b"})
    tag = uuid4()
    tags = root.get("tags", type=Map)
    tags[str(tag)] = Map({"name": "t\x00g", "color": "gray"})
    tags[str(tag).upper()] = Map({"name": "twin", "color": "gray"})
    return page


def test_a_tree_is_read_whatever_it_holds() -> None:
    root: Doc[Any] = Doc()
    page = _hostile_tree(root)
    nodes = read_tree(root)
    assert len(nodes) == len({n.id for n in nodes}) == 3
    assert {n.trashed_at_ms for n in nodes} == {MAX_INSTANT, 0.0}
    assert {(n.title, n.order, n.icon, n.kind) for n in nodes} == {("ab", "a", "", "page")}
    assert page in {n.id for n in nodes}
    assert [t.name for t in read_tags(root).tags] == ["tg"]


@pytest.mark.db
async def test_the_server_starts_whatever_a_tree_holds(
    app: FastAPI, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = app.state.services
    root: Doc[Any] = Doc()
    page = _hostile_tree(root)
    root_id = f"space-{alice.workspace_id}"
    await services.hub.apply_server_update(root_id, root.get_update())
    await prepare_instance(services)
    assert await services.documents.get_page(page) is not None

    # A tree that cannot be projected at all does not stop the others.
    done: list[UUID] = []
    real = services.documents.replace_tree

    async def replace(workspace_id: UUID, *args: Any) -> None:
        if workspace_id == uuid.UUID(alice.workspace_id):
            raise ValueError("broken")
        await real(workspace_id, *args)
        done.append(workspace_id)

    monkeypatch.setattr(services.documents, "replace_tree", replace)
    await prepare_instance(services)
    others = await services.workspaces.list_all(include_deleted=True)
    assert len(done) == len(others) - 1


def _crossed() -> tuple[Doc[Any], UUID, UUID, UUID]:
    a, b, c = uuid4(), uuid4(), uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(i, "page", n) for i, n in ((a, "A"), (b, "B"), (c, "C"))], None)
    pages = root.get("pages", type=Map)
    pages[str(a)]["parent"], pages[str(b)]["parent"] = str(b), str(a)
    return root, a, b, c


def test_a_page_moves_under_pages_that_cross() -> None:
    root, a, b, c = _crossed()
    for parent in (a, b):
        move_page(root, c, parent)
        assert root.get("pages", type=Map)[str(c)]["parent"] == str(parent)
    # One of the two is above the other: only one move is refused.
    refused = 0
    for page, parent in ((a, b), (b, a)):
        try:
            move_page(_copy(root), page, parent)
        except OperationError:
            refused += 1
    assert refused == 1


@pytest.mark.db
@pytest.mark.parametrize("depth", [1, 2])
async def test_a_page_merges_with_the_one_above_it(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, depth: int
) -> None:
    shared = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "M"})
    root_id = shared.json()["root_doc_id"]
    top, *chain = (uuid4() for _ in range(depth + 2))
    root: Doc[Any] = Doc()
    items = [NewItem(top, "page", "Top")]
    for index, page in enumerate(chain):
        items.append(NewItem(page, "page", f"P{index}", parent_id=(top, *chain)[index]))
    add_items(root, items, None)
    other, kept = chain[0], chain[-1]
    root.get("pages", type=Map)[str(other)]["aiAccess"] = "off"
    services = app.state.services
    await services.hub.apply_server_update(root_id, root.get_update())
    await services.projector.flush()
    merged = await client.post(
        f"/api/v1/pages/{kept}/merge", headers=admin.headers, json={"page_id": str(other)}
    )
    assert merged.status_code == 204, merged.text
    pages = {n.id: n for n in read_tree(await services.load_doc(root_id))}
    assert pages[kept].parent_id == top
    # What the page above kept from assistants, it still does once out of it.
    entries = (await services.load_doc(root_id)).get("pages", type=Map)
    assert entries[str(kept)]["aiAccess"] == "off"
    if depth == 2:
        assert pages[chain[1]].parent_id == kept
    moved = await client.post(
        f"/api/v1/pages/{top}/move", headers=admin.headers, json={"parent_id": str(kept)}
    )
    assert moved.status_code == 422


def test_a_schedule_that_never_comes_is_refused() -> None:
    now = datetime(2026, 12, 25, tzinfo=UTC)
    with pytest.raises(ScheduleError):
        latest_occurrence({"every": "cron", "cron": "0 0 30 2 *"}, now, zone_of({}, "UTC"))
    assert zone_of({"time_zone": "x" * 5000}, "UTC").key == "UTC"
    zone = zone_of({}, "UTC")
    assert date_moment("9999-12-31", {"when": "after", "days": 5}, zone) is None
    assert date_moment("0001-01-01", {"when": "before", "days": 5}, zone) is None


@pytest.mark.db
async def test_a_failed_schedule_does_not_stop_the_others(
    app: FastAPI, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    services = app.state.services
    triggers = TimeTriggers(services)
    seen: list[str] = []

    class Item:
        def __init__(self, name: str) -> None:
            self.id, self.trigger = name, {"type": "core.schedule"}

    async def active(_: object) -> list[Item]:
        return [Item("broken"), Item("fine")]

    async def schedule(item: Item, _: datetime) -> int:
        seen.append(str(item.id))
        if item.id == "broken":
            raise RuntimeError
        return 1

    monkeypatch.setattr(services.automations, "active_with", active)
    monkeypatch.setattr(triggers, "_schedule", schedule)
    assert await triggers.fire(datetime.now(UTC)) == 1
    assert seen == ["broken", "fine"]
