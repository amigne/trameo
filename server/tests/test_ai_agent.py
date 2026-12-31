"""The "Run an AI agent" action of automations (#97): what it sends, where it writes, and
its failures."""

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pycrdt import XmlFragment

from tests.conftest import Account, MakeAccount
from tests.test_ai import FakeProvider, _add, _team, fake  # noqa: F401
from trameo.ai import agent_prompt, fit_pages
from trameo.ai.prompts import ContextPage
from trameo.api.page_triggers import CURSOR, PageTriggers
from trameo.blocks import fragment_to_json

pytestmark = pytest.mark.db


def test_agent_prompt_names_the_pages_and_the_day() -> None:
    page = ContextPage(UUID(int=1), "Inbox", "# Inbox\n\nThree notes.")
    prompt = agent_prompt("fr", fit_pages([page], 10_000), "Team", "Digest", "2026-12-13")
    assert "French" in prompt
    assert "Today is 2026-12-13." in prompt
    assert "Three notes." in prompt
    assert "“Digest”" in prompt
    assert "You were given no page to read." in agent_prompt(
        "en", fit_pages([], 10_000), "Team", "", "2026-12-13"
    )


def _texts(content: dict[str, Any]) -> list[str]:
    def plain(node: dict[str, Any]) -> str:
        if node.get("type") == "text":
            return str(node["text"])
        return "".join(plain(c) for c in node.get("content", []))

    return [plain(b) for b in content.get("content", [])]


async def _content(services: Any, page_id: UUID) -> list[str]:
    doc = await services.load_doc(str(page_id))
    return _texts(fragment_to_json(doc.get("content", type=XmlFragment)))


async def _agent(
    client: httpx.AsyncClient, account: Account, workspace: str, config: dict[str, Any]
) -> str:
    created = await client.post(
        f"/api/v1/workspaces/{workspace}/automations",
        headers=account.headers,
        json={
            "name": "Digest",
            "trigger": {"type": "core.manual"},
            "steps": [
                {"id": "agent", "type": "action", "action": "core.ai_agent", "config": config}
            ],
        },
    )
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _run(client: httpx.AsyncClient, account: Account, automation_id: str) -> Any:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    started = await client.post(f"/api/v1/automations/{automation_id}/run", headers=account.headers)
    assert started.status_code == 202, started.text
    await services.automations.run_due()
    return await services.automations.get_run(UUID(started.json()["id"]))


async def test_agent_reads_and_writes(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    make_account: MakeAccount,
) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    workspace, (projet, tache, autre) = await _team(client, alice)
    await _add(client, alice)
    fake.answer = ["## Résumé\n\n", "Le budget est de 42 francs."]

    appending = await _agent(
        client,
        alice,
        workspace,
        {
            "prompt": "Résume le projet",
            "sources": str(projet),
            "mode": "append",
            "page": str(autre),
        },
    )
    run = await _run(client, alice, appending)
    assert run.state == "succeeded", (run.error, run.log)
    entry = run.log[0]
    assert (entry["page_id"], entry["input_tokens"], entry["output_tokens"]) == (str(autre), 40, 4)
    assert await _content(services, autre) == [
        "Sans rapport.",
        "Résumé",
        "Le budget est de 42 francs.",
    ]
    sent = fake.chats[-1]["body"]["messages"]
    system = sent[0]["content"]
    # The source and its subpages, not the other pages.
    assert "Le budget est de **42** francs." in system
    assert "Une tâche secrète." in system
    assert "Sans rapport." not in system
    assert sent[-1]["content"] == "Résume le projet"
    usage = await client.get("/api/v1/ai/usage", headers=alice.headers)
    assert sum(line["input_tokens"] for line in usage.json()) >= 40

    replacing = await _agent(
        client, alice, workspace, {"prompt": "Réécris", "mode": "replace", "page": str(tache)}
    )
    assert (await _run(client, alice, replacing)).state == "succeeded"
    assert await _content(services, tache) == ["Résumé", "Le budget est de 42 francs."]

    creating = await _agent(
        client,
        alice,
        workspace,
        {
            "prompt": "Un digest",
            "mode": "new_page",
            "title": "Digest {{date}}",
            "folder": str(projet),
        },
    )
    run = await _run(client, alice, creating)
    assert run.state == "succeeded", (run.error, run.log)
    new_page = UUID(run.log[-1]["page_id"])
    page = await services.documents.get_page(new_page)
    assert page is not None
    assert page.parent_id == projet
    assert page.title.startswith("Digest 20")
    assert await _content(services, new_page) == ["Résumé", "Le budget est de 42 francs."]


async def test_agent_failures(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
) -> None:
    workspace, (projet, _, autre) = await _team(client, alice)
    config = {"prompt": "Résume", "sources": str(projet), "mode": "append", "page": str(autre)}
    no_key = await _run(client, alice, await _agent(client, alice, workspace, config))
    assert (no_key.state, no_key.error) == ("failed", "No AI key can be used for this automation.")
    assert fake.chats == []

    await _add(client, alice)
    fake.fail_chat = 401
    refused = await _run(client, alice, await _agent(client, alice, workspace, config))
    assert refused.state == "failed"
    assert refused.error is not None
    assert refused.error.startswith("The AI provider failed")


async def test_agent_refuses_a_restricted_trigger_page(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
) -> None:
    """The values of the trigger page reach the agent's prompt through its variables, so a
    trigger page the model may not read stops the agent before anything is sent (#714)."""
    from tests.test_ai_access import _restrict

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    workspace, (projet, _tache, autre) = await _team(client, alice)
    await _add(client, alice)
    await _restrict(client, workspace, projet, "off")
    automation = await _agent(
        client,
        alice,
        workspace,
        {"prompt": "Résume {{trigger.page.title}}", "mode": "append", "page": str(autre)},
    )
    run = await services.automations.start(
        UUID(automation), {"page_id": str(projet)}, triggered_by=UUID(alice.user_id)
    )
    assert run is not None
    await services.automations.run_due()
    done = await services.automations.get_run(run.id)
    assert done.state == "failed"
    assert "AI is turned off" in (done.error or "")
    # The provider was never asked.
    assert fake.chats == []

    # Nor for a page nobody knows the setting of.
    run = await services.automations.start(
        UUID(automation), {"page_id": str(uuid4()), "title": "?"}, triggered_by=UUID(alice.user_id)
    )
    await services.automations.run_due()
    done = await services.automations.get_run(run.id)
    assert done.state == "failed"
    assert "cannot be found" in (done.error or "")
    assert fake.chats == []


async def test_agent_of_a_manager_run_by_an_owner(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    make_account: MakeAccount,
) -> None:
    """An automation written by an editor allowed to manage automations (#211), run for an
    owner: the agent spends neither the owner's keys nor their quota (#709), and a folder
    it may not write is refused before the model is asked (#710)."""
    workspace, (projet, _tache, autre) = await _team(client, alice)
    editor = await make_account(workspace, "editor")
    granted = await client.put(
        f"/api/v1/workspaces/{workspace}/members/{editor.user_id}/automations",
        headers=alice.headers,
        json={"granted": True},
    )
    assert granted.status_code == 200, granted.text
    await _add(client, alice)  # the owner's personal key
    asked = len(fake.chats)

    theirs = await _agent(
        client,
        editor,
        workspace,
        {"prompt": "Résume", "sources": str(projet), "mode": "append", "page": str(autre)},
    )
    run = await _run(client, alice, theirs)
    assert run.state == "failed"
    assert "No AI key" in (run.error or "")
    assert len(fake.chats) == asked

    # The owner's own automation still uses the owner's key; a foreign folder is refused
    # before the model is asked.
    other = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Other"})
    folder = await client.post(
        f"/api/v1/workspaces/{other.json()['id']}/pages",
        headers=alice.headers,
        json={"title": "Elsewhere"},
    )
    mine = await _agent(
        client,
        alice,
        workspace,
        {"prompt": "Un digest", "mode": "new_page", "title": "D", "folder": folder.json()["id"]},
    )
    run = await _run(client, alice, mine)
    assert run.state == "failed"
    assert len(fake.chats) == asked


async def test_agent_of_an_owner_run_by_a_member(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    make_account: MakeAccount,
) -> None:
    """An owner's automation run for a member who clicks its button spends the owner's keys,
    never the member's personal keys (#738): the owner has no key here, so the agent stops
    without asking the model, and the member's key is left untouched."""
    from tests.test_buttons import _write_button

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    workspace, (_projet, _tache, autre) = await _team(client, alice)
    member = await make_account(workspace, "editor")
    await _add(client, member)  # the member's personal key, not the owner's
    asked = len(fake.chats)
    automation = await _agent(
        client, alice, workspace, {"prompt": "Un digest", "mode": "append", "page": str(autre)}
    )
    await _write_button(services, str(autre), automation, "editors")
    clicked = await client.post(f"/api/v1/pages/{autre}/buttons/b1/run", headers=member.headers)
    assert clicked.status_code == 202, clicked.text
    await services.automations.run_due()
    run = await services.automations.get_run(UUID(clicked.json()["id"]))
    assert run.state == "failed"
    assert "No AI key" in (run.error or "")
    assert len(fake.chats) == asked


async def test_agent_run_by_a_reader_asks_no_model(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    make_account: MakeAccount,
) -> None:
    """A reader clicking a button of an automation with an AI agent: the agent writes, so
    the model is never asked, nor a key spent (#713)."""
    from tests.test_buttons import _write_button

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    workspace, (_projet, _tache, autre) = await _team(client, alice)
    editor = await make_account(workspace, "editor")
    viewer = await make_account(workspace, "viewer")
    granted = await client.put(
        f"/api/v1/workspaces/{workspace}/members/{editor.user_id}/automations",
        headers=alice.headers,
        json={"granted": True},
    )
    assert granted.status_code == 200, granted.text
    await _add(client, editor)
    asked = len(fake.chats)
    theirs = await _agent(
        client, editor, workspace, {"prompt": "Un digest", "mode": "new_page", "title": "D"}
    )
    await _write_button(services, str(autre), theirs, "readers")
    clicked = await client.post(f"/api/v1/pages/{autre}/buttons/b1/run", headers=viewer.headers)
    assert clicked.status_code == 202, clicked.text
    await services.automations.run_due()
    run = await services.automations.get_run(UUID(clicked.json()["id"]))
    assert run.state == "failed"
    assert len(fake.chats) == asked


async def test_agent_online_refuses_what_a_local_step_wrote(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
) -> None:
    """An earlier step made by a local model may quote pages limited to local models: an
    online key does not go on from there."""
    from types import SimpleNamespace

    from trameo.api.ai_agent import AiAgent
    from trameo.api.automation_actions import PageActions
    from trameo.automations import StepError

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    workspace, (_projet, _tache, autre) = await _team(client, alice)
    await _add(client, alice)

    async def allowed(*_args: Any) -> None:
        return None

    context: Any = SimpleNamespace(
        variables={"trigger": {}, "steps": {"first": {"text": "Budget", "local_only": True}}},
        acting_id=UUID(alice.user_id),
        author_id=UUID(alice.user_id),
        workspace_id=UUID(workspace),
        require_workspace=allowed,
        require_page=allowed,
    )
    agent = AiAgent(services, PageActions(services))
    with pytest.raises(StepError, match="local model"):
        await agent.run(context, {"prompt": "Budget", "mode": "append", "page": str(autre)})
    assert fake.chats == []


async def test_agent_on_a_local_key_reaches_a_local_address_only(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The address is checked again when the connection is made: the name of the key may lead
    elsewhere by then."""
    from trameo.core.network import BlockedAddress

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    workspace, (_projet, _tache, autre) = await _team(client, alice)
    await _add(client, alice)
    asked: list[bool] = []

    async def stream(*_args: Any, local: bool, **_kwargs: Any) -> Any:
        asked.append(local)
        raise BlockedAddress("elsewhere")
        yield

    async def is_local(_key: Any) -> bool:
        return True

    monkeypatch.setattr("trameo.api.ai_context.key_is_local", is_local)
    monkeypatch.setattr(services.ai, "stream", stream)
    agent = await _agent(
        client, alice, workspace, {"prompt": "Budget", "mode": "append", "page": str(autre)}
    )
    run = await _run(client, alice, agent)
    assert asked, (run.error, run.log)
    assert all(asked)


async def test_agent_takes_a_local_key_for_what_only_a_local_model_may_read(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first key is an online one: it stays the choice for the other pages (#971)."""
    from tests.test_ai_access import _restrict

    workspace, (projet, _tache, autre) = await _team(client, alice)
    for label in ("Local", "Online"):
        added = await _add(client, alice, label=label)
        assert added.status_code == 201, added.text

    async def is_local(key: Any) -> bool:
        return bool(key.label == "Local")

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    stream = services.ai.stream
    used: list[str] = []

    def anywhere(key: Any, *args: Any, **kwargs: Any) -> Any:
        used.append(key.label)
        return stream(key, *args, **{**kwargs, "local": False})

    monkeypatch.setattr("trameo.api.ai_context.key_is_local", is_local)
    monkeypatch.setattr(services.ai, "stream", anywhere)
    # `Online` first, whatever the order the keys are given in.
    usable = services.ai.usable_keys

    async def ordered(*args: Any, **kwargs: Any) -> Any:
        return sorted(await usable(*args, **kwargs), key=lambda k: k.label, reverse=True)

    monkeypatch.setattr(services.ai, "usable_keys", ordered)
    await _restrict(client, workspace, projet, "local")
    for source, expected in ((autre, "Online"), (projet, "Local")):
        agent = await _agent(
            client,
            alice,
            workspace,
            {"prompt": "Sum up", "sources": str(source), "mode": "append", "page": str(autre)},
        )
        run = await _run(client, alice, agent)
        assert run.state == "succeeded", (run.error, run.log)
        assert used[-1] == expected


async def test_agent_online_refuses_what_a_local_run_wrote(
    client: httpx.AsyncClient,
    fake: FakeProvider,  # noqa: F811
    alice: Account,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The page a local model writes triggers another automation, then a third one through a
    step without AI: neither passes the text on to an online model."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    workspace, (projet, _tache, _autre) = await _team(client, alice)
    await _add(client, alice)
    local = True

    async def is_local(_key: Any) -> bool:
        return local

    stream = services.ai.stream

    def anywhere(*args: Any, **kwargs: Any) -> Any:
        return stream(*args, **{**kwargs, "local": False})

    monkeypatch.setattr("trameo.api.ai_context.key_is_local", is_local)
    monkeypatch.setattr(services.ai, "stream", anywhere)

    async def automation(trigger: dict[str, Any], *steps: tuple[str, dict[str, Any]]) -> UUID:
        created = await client.post(
            f"/api/v1/workspaces/{workspace}/automations",
            headers=alice.headers,
            json={
                "name": "Chain",
                "trigger": trigger,
                "steps": [
                    {"id": f"s{i}", "type": "action", "action": action, "config": config}
                    for i, (action, config) in enumerate(steps)
                ],
            },
        )
        assert created.status_code == 201, created.text
        return UUID(created.json()["id"])

    agent = ("core.ai_agent", {"prompt": "Budget", "mode": "new_page", "title": "Local"})
    first = await automation({"type": "core.manual"}, agent)
    copy = ("core.create_page", {"title": "{{trigger.title}}", "folder": str(projet)})
    second = await automation({"type": "core.page_created", "config": {}}, copy)
    asks = ("core.ai_agent", {"prompt": "{{trigger.title}}", "mode": "new_page", "title": "Out"})
    third = await automation({"type": "core.page_created", "config": {}}, asks)
    # Past every change made before: those of the pages above, and of the earlier tests, which
    # may leave gaps in the ids that the dispatcher waits for.
    await services.automations.set_cursor(CURSOR, await services.store.last_id())

    started = await client.post(f"/api/v1/automations/{first}/run", headers=alice.headers)
    assert started.status_code == 202, started.text
    await services.automations.run_due()
    assert (await services.automations.get_run(UUID(started.json()["id"]))).state == "succeeded"
    asked = len(fake.chats)
    local = False
    for _ in range(6):
        await PageTriggers(services).dispatch_due()
        await services.automations.run_due()
    assert len(fake.chats) == asked
    runs = [r for r in await services.automations.runs(third) if r.reason is None]
    assert {1, 2} <= {r.depth for r in runs}
    assert all(r.state == "failed" and "local model" in (r.error or "") for r in runs)
    assert any(r.state == "succeeded" for r in await services.automations.runs(second))
