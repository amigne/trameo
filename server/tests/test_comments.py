"""Comments (ADR 0031): the check of devices' updates, rights through sync, the REST API
and the notifications."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Array, Doc, Map

from tests.conftest import Account, MakeAccount, attach_page
from tests.yclient import YClient, eventually
from trameo.comments import (
    CommentError,
    body_from_text,
    check_body,
    mentioned,
    plain_text,
    read_threads,
    refusal,
)
from trameo.comments.document import (
    MAX_ID_CHARS,
    _comment_refusal,
    _roots,
    _thread_refusal,
    _valid_anchor,
    _valid_comment,
    _valid_thread,
    add_comment,
)

ME, OTHER = str(uuid4()), str(uuid4())


def _body(text: str, *mentions: str) -> dict[str, Any]:
    content: list[dict[str, Any]] = [{"type": "text", "text": text}]
    for user_id in mentions:
        content.append({"type": "mention", "attrs": {"userId": user_id, "label": "Someone"}})
    return {"type": "doc", "content": [{"type": "paragraph", "content": content}]}


def _change(doc: Doc[Any], write: Any) -> bytes:
    """The update made by `write` on a copy of `doc` (a device's edit)."""
    device: Doc[Any] = Doc()
    device.apply_update(doc.get_update())
    before = device.get_state()
    with device.transaction():
        write(device)
    return device.get_update(before)


def _with_thread(author: str = OTHER) -> tuple[Doc[Any], str, str]:
    doc: Doc[Any] = Doc()
    thread_id, _ = add_comment(doc, author, _body("first"))
    [comment] = read_threads(doc)[0].comments
    return doc, thread_id, comment.id


def _comment(thread: str, author: str, text: str = "hi") -> dict[str, Any]:
    return {"thread": thread, "author": author, "createdAt": 1.0, "body": _body(text)}


# --- Bodies and the check -----------------------------------------------------


def test_bodies() -> None:
    body = _body("Look ", ME)
    assert mentioned(body) == {ME}
    assert plain_text(body) == "Look @Someone"
    assert plain_text(body_from_text("one\n\ntwo")) == "one\n\ntwo"
    assert check_body(body) is body
    for bad in (
        {"type": "doc", "content": []},
        {"type": "doc", "content": [{"type": "heading"}]},
        {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "image"}]}]},
        body_from_text("   "),
    ):
        with pytest.raises(CommentError):
            check_body(bad)


def test_own_comments_are_accepted() -> None:
    doc, thread_id, comment_id = _with_thread(author=ME)

    def reply(d: Doc[Any]) -> None:
        d.get("comments", type=Map)[str(uuid4())] = _comment(thread_id, ME)

    def new_thread(d: Doc[Any]) -> None:
        t = str(uuid4())
        anchor = {"quote": "x"}
        d.get("threads", type=Map)[t] = {"createdAt": 2.0, "createdBy": ME, "anchor": anchor}
        d.get("comments", type=Map)[str(uuid4())] = _comment(t, ME)

    def edit(d: Doc[Any]) -> None:
        old = d.get("comments", type=Map)[comment_id]
        d.get("comments", type=Map)[comment_id] = old | {"body": _body("new"), "editedAt": 3.0}

    def resolve(d: Doc[Any]) -> None:
        old = d.get("threads", type=Map)[thread_id]
        d.get("threads", type=Map)[thread_id] = old | {"resolvedAt": 4.0, "resolvedBy": ME}

    def remove_last(d: Doc[Any]) -> None:
        del d.get("comments", type=Map)[comment_id]
        del d.get("threads", type=Map)[thread_id]

    for write in (reply, new_thread, edit, resolve, remove_last):
        assert refusal(doc, _change(doc, write), ME, may_manage=False) is None, write.__name__


def test_other_accounts_comments_are_protected() -> None:
    doc, thread_id, comment_id = _with_thread(author=OTHER)

    def forge(d: Doc[Any]) -> None:
        d.get("comments", type=Map)[str(uuid4())] = _comment(thread_id, OTHER)

    def orphan(d: Doc[Any]) -> None:
        d.get("comments", type=Map)[str(uuid4())] = _comment("nowhere", ME)

    def edit(d: Doc[Any]) -> None:
        old = d.get("comments", type=Map)[comment_id]
        d.get("comments", type=Map)[comment_id] = old | {"body": _body("vandal")}

    def remove(d: Doc[Any]) -> None:
        del d.get("comments", type=Map)[comment_id]

    def remove_thread(d: Doc[Any]) -> None:
        del d.get("threads", type=Map)[thread_id]

    def move_anchor(d: Doc[Any]) -> None:
        old = d.get("threads", type=Map)[thread_id]
        d.get("threads", type=Map)[thread_id] = old | {"anchor": {"quote": "elsewhere"}}

    def resolve_as_other(d: Doc[Any]) -> None:
        old = d.get("threads", type=Map)[thread_id]
        d.get("threads", type=Map)[thread_id] = old | {"resolvedAt": 1.0, "resolvedBy": OTHER}

    def other_root(d: Doc[Any]) -> None:
        d.get("content", type=Map)["x"] = 1

    for write in (forge, orphan, edit, remove, remove_thread, move_anchor, resolve_as_other):
        assert refusal(doc, _change(doc, write), ME, may_manage=False), write.__name__
    assert refusal(doc, _change(doc, other_root), ME, may_manage=True)
    # An owner may delete any comment, and a whole thread.
    assert refusal(doc, _change(doc, remove), ME, may_manage=True) is None
    assert refusal(doc, _change(doc, remove_thread), ME, may_manage=True) is None

    def resolve(d: Doc[Any]) -> None:
        old = d.get("threads", type=Map)[thread_id]
        d.get("threads", type=Map)[thread_id] = old | {"resolvedAt": 1.0, "resolvedBy": ME}

    # Anyone who may comment resolves a thread.
    assert refusal(doc, _change(doc, resolve), ME, may_manage=False) is None


# --- One validator per entry type (#545) --------------------------------------


def test_valid_comment_allows_its_own_keys_only() -> None:
    good = _comment("t", ME)
    assert _valid_comment(good)
    assert _valid_comment(good | {"editedAt": 2.0})
    for bad in (
        good | {"extra": "x" * 1000},
        good | {"thread": "t" * (MAX_ID_CHARS + 1)},
        good | {"createdAt": 1e300},
        good | {"createdAt": True},
        good | {"editedAt": "yesterday"},
        good | {"body": {"type": "doc", "content": [{"type": "image", "attrs": {}}]}},
        good | {"body": {"type": "doc", "content": [{"type": "paragraph", "content": "x"}]}},
        good | {"body": _body("x" * 30_000)},
        "not a comment",
    ):
        assert not _valid_comment(bad), bad


def test_valid_thread_and_anchor() -> None:
    good = {"createdAt": 1.0, "createdBy": ME}
    assert _valid_thread(good)
    assert _valid_thread(good | {"anchor": {"start": {"a": 1}, "end": None, "quote": "q"}})
    assert _valid_thread(good | {"resolvedAt": 2.0, "resolvedBy": ME})
    for bad in (
        good | {"color": "red"},
        good | {"createdBy": 7},
        good | {"resolvedAt": float("inf")},
        good | {"resolvedBy": ["x"]},
        good | {"anchor": "here"},
    ):
        assert not _valid_thread(bad), bad
    assert not _valid_anchor({"quote": "q", "note": "x"})
    assert not _valid_anchor({"quote": "q" * 501})
    assert not _valid_anchor({"start": "x" * 5_000, "quote": ""})


def test_comment_and_thread_refusals() -> None:
    threads = {"t": {"createdAt": 1.0, "createdBy": OTHER}}
    mine = _comment("t", ME)
    assert _comment_refusal(None, mine, ME, threads) is None
    assert _comment_refusal(None, _comment("t", OTHER), ME, threads)
    assert _comment_refusal(None, _comment("u", ME), ME, threads)
    assert _comment_refusal(mine, mine | {"createdAt": 9.0}, ME, threads)
    assert _comment_refusal(mine, mine | {"body": _body("edited")}, ME, threads) is None
    thread = {"createdAt": 1.0, "createdBy": ME}
    assert _thread_refusal(None, thread, ME) is None
    assert _thread_refusal(None, thread, OTHER)
    assert _thread_refusal(thread, thread | {"createdAt": 2.0}, ME)
    assert _thread_refusal(thread, thread | {"resolvedAt": 2.0, "resolvedBy": OTHER}, ME)


def test_roots_must_be_maps() -> None:
    doc: Doc[Any] = Doc()
    doc["threads"] = Array([{"createdAt": 1.0, "createdBy": OTHER}])
    assert _roots(doc) is None
    other: Doc[Any] = Doc()
    other["comments"] = Map({"c": _comment("t", ME)})
    assert _roots(other) == ({}, {"c": _comment("t", ME)})


def test_refusal_bounds_the_document(monkeypatch: pytest.MonkeyPatch) -> None:
    doc, thread_id, _ = _with_thread(author=ME)

    def reply(d: Doc[Any]) -> None:
        d.get("comments", type=Map)[str(uuid4())] = _comment(thread_id, ME)

    plain: Doc[Any] = Doc()
    plain["threads"] = Array([1])
    assert refusal(Doc(), plain.get_update(), ME, may_manage=True) == "unknown top-level type"
    assert refusal(doc, _change(doc, reply), ME, may_manage=False) is None
    monkeypatch.setattr("trameo.comments.document.MAX_COMMENTS", 1)
    assert refusal(doc, _change(doc, reply), ME, may_manage=False) == "too many comments"


# --- Sync ---------------------------------------------------------------------


async def _shared(client: httpx.AsyncClient, admin: Account) -> str:
    response = await client.post(
        "/api/v1/workspaces", headers=admin.headers, json={"name": "Commentaires"}
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def test_commenters_write_comments_but_not_the_page(
    server_url: str,
    migrated: str,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
) -> None:
    workspace_id = await _shared(client, admin)
    commenter = await make_account(workspace_id, "commenter")
    viewer = await make_account(workspace_id, "viewer")
    page = await attach_page(migrated, workspace_id)
    comments = f"comments-{page}"
    async with YClient(server_url, comments, headers=admin.headers) as owner:
        async with YClient(server_url, comments, headers=commenter.headers) as device:
            thread = str(uuid4())
            with device.doc.transaction():
                device.doc.get("threads", type=Map)[thread] = {
                    "createdAt": 1.0,
                    "createdBy": commenter.user_id,
                }
                device.doc.get("comments", type=Map)[str(uuid4())] = _comment(
                    thread, commenter.user_id, "Bonjour"
                )
            await eventually(lambda: len(read_threads(owner.doc)) == 1)
            # A comment forged in the owner's name is refused, and not forwarded.
            device.doc.get("comments", type=Map)[str(uuid4())] = _comment(thread, admin.user_id)
            await eventually(lambda: device.denied == ["write"])
            await asyncio.sleep(0.2)
            assert len(read_threads(owner.doc)[0].comments) == 1
        async with YClient(server_url, page, headers=commenter.headers) as content:
            content.text.insert(0, "Vandale")
            await eventually(lambda: content.denied == ["write"])
        async with YClient(server_url, comments, headers=viewer.headers) as reader:
            await eventually(lambda: len(read_threads(reader.doc)) == 1)
            reader.doc.get("comments", type=Map)[str(uuid4())] = _comment(thread, viewer.user_id)
            await eventually(lambda: reader.denied == ["write"])


async def test_comments_of_an_inaccessible_page_are_refused(
    server_url: str, migrated: str, client: httpx.AsyncClient, admin: Account, alice: Account
) -> None:
    page = await attach_page(migrated, await _shared(client, admin))
    async with YClient(
        server_url, f"comments-{page}", headers=alice.headers, wait=False
    ) as outsider:
        await eventually(lambda: outsider.denied == ["read"])


# --- REST API -----------------------------------------------------------------


async def test_comment_api(
    app: FastAPI,
    migrated: str,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
) -> None:
    workspace_id = await _shared(client, admin)
    commenter = await make_account(workspace_id, "commenter")
    viewer = await make_account(workspace_id, "viewer")
    page = await attach_page(migrated, workspace_id)
    url = f"/api/v1/pages/{page}/comments"

    assert (await client.get(url, headers=viewer.headers)).json() == {"threads": []}
    refused = await client.post(url, headers=viewer.headers, json={"text": "Non"})
    assert refused.status_code == 403
    empty = await client.post(url, headers=commenter.headers, json={"text": " "})
    assert empty.status_code == 422

    created = await client.post(url, headers=commenter.headers, json={"text": "Une question"})
    assert created.status_code == 201, created.text
    thread = created.json()
    assert thread["quote"] is None
    assert thread["created_by"] == commenter.user_id
    [first] = thread["comments"]
    assert first["text"] == "Une question"

    reply = await client.post(
        url,
        headers=admin.headers,
        json={"thread_id": thread["id"], "body": _body("Réponse ", commenter.user_id)},
    )
    assert reply.status_code == 201, reply.text
    second = reply.json()["comments"][1]
    assert second["text"] == "Réponse @Someone"
    missing = await client.post(url, headers=admin.headers, json={"thread_id": "x", "text": "?"})
    assert missing.status_code == 404

    # Only its author edits a comment.
    other = await client.patch(f"{url}/{first['id']}", headers=admin.headers, json={"text": "!"})
    assert other.status_code == 403
    edited = await client.patch(
        f"{url}/{first['id']}", headers=commenter.headers, json={"text": "Une meilleure question"}
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["edited_at"] is not None

    resolved = await client.patch(
        f"{url}/threads/{thread['id']}", headers=commenter.headers, json={"resolved": True}
    )
    assert resolved.json()["resolved_by"] == commenter.user_id
    reopened = await client.patch(
        f"{url}/threads/{thread['id']}", headers=admin.headers, json={"resolved": False}
    )
    assert reopened.json()["resolved_at"] is None

    # A commenter may not delete the owner's reply; the owner may delete theirs.
    assert (
        await client.delete(f"{url}/{second['id']}", headers=commenter.headers)
    ).status_code == 403
    assert (await client.delete(f"{url}/{first['id']}", headers=admin.headers)).status_code == 204
    [left] = (await client.get(url, headers=viewer.headers)).json()["threads"]
    assert [c["id"] for c in left["comments"]] == [second["id"]]
    # The thread goes with its last comment.
    assert (await client.delete(f"{url}/{second['id']}", headers=admin.headers)).status_code == 204
    assert (await client.get(url, headers=viewer.headers)).json() == {"threads": []}


# --- Notifications ------------------------------------------------------------


async def test_mentions_and_replies_are_notified(
    app: FastAPI,
    migrated: str,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
) -> None:
    services = app.state.services
    workspace_id = await _shared(client, admin)
    bob = await make_account(workspace_id, "commenter")
    carol = await make_account(workspace_id, "viewer")
    page = await attach_page(migrated, workspace_id)
    url = f"/api/v1/pages/{page}/comments"

    # Bob opens a thread and names Carol (a reader) and someone outside the workspace.
    outsider = str(uuid4())
    thread = (
        await client.post(
            url, headers=bob.headers, json={"body": _body("Voir ", carol.user_id, outsider)}
        )
    ).json()
    await services.comment_projector.flush()
    carol_list = (await client.get("/api/v1/notifications", headers=carol.headers)).json()
    assert carol_list["unread"] == 1
    [mention] = carol_list["items"]
    assert mention["event_type"] == "comments.mention"
    assert mention["page_id"] == page
    assert mention["thread_id"] == thread["id"]
    assert mention["actor_id"] == bob.user_id
    assert mention["excerpt"] == "Voir @Someone@Someone"
    assert (await client.get("/api/v1/notifications", headers=bob.headers)).json()["items"] == []

    # The owner replies: Bob is told; Carol, who did not write in the thread, is not.
    await client.post(url, headers=admin.headers, json={"thread_id": thread["id"], "text": "OK"})
    await services.comment_projector.flush()
    [reply] = (await client.get("/api/v1/notifications", headers=bob.headers)).json()["items"]
    assert reply["event_type"] == "comments.reply"
    assert reply["actor_name"] == "Admin"
    assert (await client.get("/api/v1/notifications", headers=carol.headers)).json()["unread"] == 1

    # Marked read.
    read = await client.post(
        "/api/v1/notifications/read", headers=carol.headers, json={"ids": [mention["id"]]}
    )
    assert read.status_code == 204
    after = (await client.get("/api/v1/notifications", headers=carol.headers)).json()
    assert after["unread"] == 0
    assert after["items"][0]["read"]

    # A deleted comment takes its notifications with it.
    [own] = [c for c in thread["comments"]]
    await client.delete(f"{url}/{own['id']}", headers=bob.headers)
    await services.comment_projector.flush()
    assert (await client.get("/api/v1/notifications", headers=carol.headers)).json()["items"] == []


async def test_old_comments_notify_nobody(app: FastAPI, admin: Account, alice: Account) -> None:
    services = app.state.services
    doc: Doc[Any] = Doc()
    add_comment(doc, admin.user_id, _body("Ancien ", alice.user_id))
    page = uuid4()
    later = datetime.now(UTC) + timedelta(days=8)
    made = await services.comments.project(page, read_threads(doc), {alice.user_id}, now=later)
    assert made == 0
    # Edited later to name Alice again: still old.
    assert await services.comments.project(page, read_threads(doc), {alice.user_id}) == 0
