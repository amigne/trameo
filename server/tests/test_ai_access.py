"""AI access per folder or page (#112): off, local models only, or every model; the most
restrictive of a page and its ancestors applies, and nothing excluded is sent."""

from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pycrdt import Doc, Map, Text

from tests.conftest import Account
from tests.test_ai import FakeProvider, _add, _chat, _team, fake  # noqa: F401
from trameo.api import ai_context
from trameo.core.network import local_url
from trameo.documents.tree import PAGES, ai_levels, effective_parents, read_tree
from trameo.workspaces import root_doc_id


def test_levels_are_inherited_and_only_tightened() -> None:
    doc: Doc[Any] = Doc()
    ids = {name: uuid4() for name in ("folder", "child", "grandchild", "open", "loose")}
    with doc.transaction():
        pages = doc.get(PAGES, type=Map)
        pages[str(ids["folder"])] = Map({"title": Text("F"), "aiAccess": "local"})
        pages[str(ids["child"])] = Map({"title": Text("C"), "parent": str(ids["folder"])})
        pages[str(ids["grandchild"])] = Map(
            {"title": Text("G"), "parent": str(ids["child"]), "aiAccess": "off"}
        )
        # A subpage cannot loosen what its folder restricts.
        pages[str(ids["loose"])] = Map(
            {"title": Text("L"), "parent": str(ids["folder"]), "aiAccess": "all"}
        )
        pages[str(ids["open"])] = Map({"title": Text("O"), "aiAccess": "bogus"})
    nodes = read_tree(doc)
    levels = ai_levels(nodes, effective_parents(nodes))
    assert levels[ids["folder"]] == "local"
    assert levels[ids["child"]] == "local"
    assert levels[ids["grandchild"]] == "off"
    assert levels[ids["loose"]] == "local"
    assert levels[ids["open"]] == "all"


async def test_local_url() -> None:
    assert await local_url("http://127.0.0.1:11434/v1")
    assert await local_url("http://localhost:11434")
    assert await local_url("http://192.168.1.20/v1")
    assert not await local_url("https://8.8.8.8/v1")
    assert not await local_url(None)
    assert not await local_url("https://does-not-resolve.invalid/v1")


async def test_the_local_host_cache_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Many distinct hosts do not grow the cache of local addresses without limit (#690)."""
    from trameo.core import network

    async def resolve(_host: str, _port: object) -> list[Any]:
        return [(None, None, None, None, ("127.0.0.1", 0))]

    monkeypatch.setattr(network.anyio, "getaddrinfo", resolve)
    network._local_hosts.clear()
    try:
        for i in range(network._LOCAL_MAX + 50):
            assert await local_url(f"http://host-{i}.test")
        assert len(network._local_hosts) <= network._LOCAL_MAX
    finally:
        network._local_hosts.clear()


async def test_a_local_page_is_not_embedded_on_an_online_index() -> None:
    """On a page limited to local models, the question is not embedded when the index's
    embedding model is online (#736): it would otherwise be sent to an online provider."""
    key = SimpleNamespace(id=uuid4(), base_url="https://8.8.8.8/v1")
    model = SimpleNamespace(id="text-embedding-3-small")

    async def embedding_key(_settings: object) -> tuple[object, object]:
        return key, model

    services = SimpleNamespace(ai=SimpleNamespace(embedding_key=embedding_key))
    result = await ai_context.question(
        services,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        None,
        "Budget?",
        None,  # type: ignore[arg-type]
        local=True,
    )
    assert result is None


async def _restrict(client: httpx.AsyncClient, workspace: str, page: UUID, level: str) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    doc_id = root_doc_id(UUID(workspace))
    source = await services.load_doc(doc_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    before = doc.get_state()
    with doc.transaction():
        doc.get(PAGES, type=Map)[str(page)]["aiAccess"] = level
    await services.hub.apply_server_update(doc_id, doc.get_update(before), None)
    await services.projector.flush()


async def _status(client: httpx.AsyncClient, user: Account, workspace: str, page: UUID) -> Any:
    response = await client.get(
        "/api/v1/ai/chat",
        headers=user.headers,
        params={"workspace_id": workspace, "page_id": str(page)},
    )
    assert response.status_code == 200, response.text
    return response.json()


pytestmark = pytest.mark.db


async def test_off_and_excluded_subpages(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
) -> None:
    workspace, (projet, tache, autre) = await _team(client, alice)
    await _add(client, alice, label="Mine")

    # A subpage turned off: never sent with its parent.
    await _restrict(client, workspace, tache, "off")
    status = await _status(client, alice, workspace, projet)
    assert [p["title"] for p in status["pages"]] == ["Projet"]
    await _chat(client, alice, workspace_id=workspace, page_id=str(projet), message="Budget ?")
    system = fake.chats[-1]["body"]["messages"][0]["content"]
    assert "42" in system
    assert "Une tâche secrète" not in system

    # In the page itself: no AI at all.
    status = await _status(client, alice, workspace, tache)
    assert status["available"] is False
    assert status["reason"] == "page_disabled"
    refused = await client.post(
        "/api/v1/ai/chat",
        headers=alice.headers,
        json={"workspace_id": workspace, "page_id": str(tache), "message": "?"},
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "ai_page_disabled"
    write = await client.get(
        "/api/v1/ai/write",
        headers=alice.headers,
        params={"workspace_id": workspace, "page_id": str(tache)},
    )
    assert write.json()["reason"] == "page_disabled"
    edit = await client.get(
        "/api/v1/ai/edit",
        headers=alice.headers,
        params={"workspace_id": workspace, "page_id": str(tache)},
    )
    assert edit.json()["reason"] == "page_disabled"
    assert (await _status(client, alice, workspace, autre))["available"] is True


async def test_local_models_only(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    admin: Account,
) -> None:
    workspace, (projet, tache, _) = await _team(client, alice)
    online = await _add(client, alice, label="Online")
    assert online.status_code == 201, online.text
    await _restrict(client, workspace, projet, "local")

    # Inherited by the subpage; an online key is not offered.
    status = await _status(client, alice, workspace, tache)
    assert status["reason"] == "no_local_key"
    local = await _add(
        client,
        admin,
        level="global",
        provider="custom",
        base_url="http://127.0.0.1:11434/v1",
        secret=None,
        label="Local",
    )
    assert local.status_code == 201, local.text
    status = await _status(client, alice, workspace, tache)
    assert status["available"] is True
    assert [k["label"] for k in status["keys"]] == ["Local"]
    refused = await client.post(
        "/api/v1/ai/chat",
        headers=alice.headers,
        json={
            "workspace_id": workspace,
            "page_id": str(projet),
            "message": "?",
            "key_id": online.json()["id"],
        },
    )
    assert refused.status_code == 404
    await _chat(client, alice, workspace_id=workspace, page_id=str(projet), message="Budget ?")
    assert fake.chats[-1]["url"].startswith("http://127.0.0.1:11434/v1")
    assert "42" in fake.chats[-1]["body"]["messages"][0]["content"]

    # Elsewhere, an online key does not read the restricted pages.
    await _chat(
        client,
        alice,
        workspace_id=workspace,
        message="Budget ?",
        key_id=online.json()["id"],
    )
    assert "42" not in fake.chats[-1]["body"]["messages"][0]["content"]


async def test_a_local_conversation_refuses_an_online_key(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    admin: Account,
) -> None:
    """A conversation started with a local model only cannot be continued with an online key
    (#683): its history may hold the content of pages limited to local models."""
    workspace, (projet, _tache, _) = await _team(client, alice)
    online = await _add(client, alice, label="Online")
    assert online.status_code == 201, online.text
    local = await _add(
        client,
        admin,
        level="global",
        provider="custom",
        base_url="http://127.0.0.1:11434/v1",
        secret=None,
        label="Local",
    )
    assert local.status_code == 201, local.text
    await _restrict(client, workspace, projet, "local")

    # Started under a page limited to local models: the conversation is local only.
    events = await _chat(
        client, alice, workspace_id=workspace, page_id=str(projet), message="Budget ?"
    )
    conversation = events[0][1]["conversation_id"]

    # It cannot be continued with an online key.
    refused = await client.post(
        "/api/v1/ai/chat",
        headers=alice.headers,
        json={
            "workspace_id": workspace,
            "conversation_id": conversation,
            "message": "Et après ?",
            "key_id": online.json()["id"],
        },
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "ai_conversation_local_only"

    # A local key still continues it.
    await _chat(
        client,
        alice,
        workspace_id=workspace,
        conversation_id=conversation,
        message="Et après ?",
        key_id=local.json()["id"],
    )
    assert fake.chats[-1]["url"].startswith("http://127.0.0.1:11434/v1")


async def test_a_conversation_continued_locally_stays_local(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    admin: Account,
) -> None:
    """Started online, then continued with a local model on a page limited to local models:
    what it holds from then on is not sent online."""
    workspace, (projet, _tache, _) = await _team(client, alice)
    online = (await _add(client, alice, label="Online")).json()["id"]
    local = await _add(
        client,
        admin,
        level="global",
        provider="custom",
        base_url="http://127.0.0.1:11434/v1",
        secret=None,
        label="Local",
    )
    await _restrict(client, workspace, projet, "local")
    events = await _chat(client, alice, workspace_id=workspace, message="Bonjour", key_id=online)
    conversation = events[0][1]["conversation_id"]
    await _chat(
        client,
        alice,
        workspace_id=workspace,
        page_id=str(projet),
        conversation_id=conversation,
        message="Budget ?",
        key_id=local.json()["id"],
    )
    asked = len(fake.chats)
    refused = await client.post(
        "/api/v1/ai/chat",
        headers=alice.headers,
        json={
            "workspace_id": workspace,
            "conversation_id": conversation,
            "message": "Et après ?",
            "key_id": online,
        },
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "ai_conversation_local_only"
    assert len(fake.chats) == asked


def test_titles_of_restricted_pages_are_not_shown() -> None:
    from types import SimpleNamespace

    from trameo.api.ai_context import shown_titles

    pages: Any = [
        SimpleNamespace(id=level, title=f"Page {level}", ai_access=level)
        for level in ("all", "local", "off")
    ]
    assert list(shown_titles(pages, local=False)) == ["all"]
    assert list(shown_titles(pages, local=True)) == ["all", "local"]
