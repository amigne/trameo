"""Tools of external MCP servers in the assistant (#217): the administrator declares a
server, a workspace chooses it, the assistant calls its tools, and a tool that changes
something waits for the person's confirmation."""

import json
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from tests.conftest import Account, MakeAccount
from tests.test_ai import KEY, _add, _chat, _sse, _team
from tests.test_ai_access import _restrict
from trameo.ai import AiService, KeyBox, Message, ToolCall, ToolSpec
from trameo.ai.providers import Calls, Delta, Done, Endpoint, stream_chat

MCP_URL = "https://mcp.example.test/mcp"
MCP_TOKEN = "Bearer mcp-secret-42"  # noqa: S105


@dataclass
class Fakes:
    """An MCP server with two tools, and an OpenAI-compatible model that calls them."""

    # Each chat request answers with the next of these: a tool call, or a text.
    answers: list[Any] = field(default_factory=list)
    chats: list[dict[str, Any]] = field(default_factory=list)
    mcp: list[dict[str, Any]] = field(default_factory=list)
    mcp_headers: list[dict[str, str]] = field(default_factory=list)

    def _mcp(self, request: httpx.Request) -> httpx.Response:
        self.mcp_headers.append(dict(request.headers))
        if request.headers.get("authorization") != MCP_TOKEN:
            return httpx.Response(401)
        message = json.loads(request.content)
        self.mcp.append(message)
        if "id" not in message:
            return httpx.Response(202)
        method = message["method"]
        if method == "initialize":
            result: Any = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "calendar"},
            }
            answer = {"jsonrpc": "2.0", "id": message["id"], "result": result}
            return httpx.Response(200, json=answer, headers={"Mcp-Session-Id": "s-1"})
        if method == "tools/list":
            result = {
                "tools": [
                    {
                        "name": "next_events",
                        "title": "Next events",
                        "description": "The next events of the calendar.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "days": {"type": "integer", "minimum": 1, "maximum": 31}
                            },
                        },
                        "annotations": {"readOnlyHint": True},
                    },
                    {
                        "name": "create_event",
                        "description": "Creates an event.",
                        "inputSchema": {
                            "$schema": "https://json-schema.org/draft/2020-12/schema",
                            "type": "object",
                            "properties": {"title": {"type": "string"}},
                        },
                    },
                ]
            }
        elif method == "tools/call":
            name = message["params"]["name"]
            args = message["params"]["arguments"]
            content = (
                "Monday: team meeting" if name == "next_events" else f"Created: {args.get('title')}"
            )
            result = {"content": [{"type": "text", "text": content}]}
            # This one answers as a stream of events.
            body = _sse(("message", {"jsonrpc": "2.0", "id": message["id"], "result": result}))
            return httpx.Response(200, content=body, headers={"Content-Type": "text/event-stream"})
        else:
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "error": {"code": -32601, "message": "no"},
                },
            )
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "mcp.example.test":
            return self._mcp(request)
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "model-a"}]})
        self.chats.append(json.loads(request.content))
        answer = self.answers.pop(0) if self.answers else "Done."
        events: list[tuple[str | None, Any]] = []
        if isinstance(answer, tuple):
            name, arguments = answer
            call = {
                "index": 0,
                "id": f"call-{len(self.chats)}",
                "function": {"name": name, "arguments": ""},
            }
            events.append((None, {"choices": [{"delta": {"tool_calls": [call]}}]}))
            for part in (arguments[: len(arguments) // 2], arguments[len(arguments) // 2 :]):
                more = {"index": 0, "function": {"arguments": part}}
                events.append((None, {"choices": [{"delta": {"tool_calls": [more]}}]}))
        else:
            events.append((None, {"choices": [{"delta": {"content": answer}}]}))
        events.append(
            (None, {"choices": [], "usage": {"prompt_tokens": 30, "completion_tokens": 5}})
        )
        events.append((None, "[DONE]"))
        return httpx.Response(200, content=_sse(*events))


@pytest.fixture
async def fakes(app: FastAPI) -> AsyncIterator[Fakes]:
    services = app.state.services
    previous = services.ai
    found = Fakes()
    services.ai = AiService(services.engine, KeyBox(os.urandom(32)), httpx.MockTransport(found))
    yield found
    services.ai = previous
    async with services.engine.begin() as conn:
        await conn.execute(text("DELETE FROM ai_keys"))
        await conn.execute(text("DELETE FROM ai_settings"))
        await conn.execute(text("DELETE FROM ai_workspace_settings"))
        await conn.execute(text("DELETE FROM ai_mcp_servers"))


pytestmark = pytest.mark.db


async def _server(client: httpx.AsyncClient, admin: Account) -> dict[str, Any]:
    added = await client.post(
        "/api/v1/admin/ai/mcp-servers",
        headers=admin.headers,
        json={"name": "Calendar", "url": MCP_URL, "secret": MCP_TOKEN},
    )
    assert added.status_code == 201, added.text
    return dict(added.json())


async def _shared(client: httpx.AsyncClient, owner: Account) -> str:
    created = await client.post("/api/v1/workspaces", headers=owner.headers, json={"name": "Team"})
    return str(created.json()["id"])


async def test_declare_and_choose(
    client: httpx.AsyncClient,
    fakes: Fakes,
    admin: Account,
    alice: Account,
    make_account: MakeAccount,
) -> None:
    refused = await client.post(
        "/api/v1/admin/ai/mcp-servers",
        headers=alice.headers,
        json={"name": "X", "url": MCP_URL},
    )
    assert refused.status_code == 403
    wrong = await client.post(
        "/api/v1/admin/ai/mcp-servers",
        headers=admin.headers,
        json={"name": "Calendar", "url": MCP_URL, "secret": "Bearer nope"},
    )
    assert wrong.status_code == 422
    assert wrong.json()["params"] == {"reason": "refused"}

    added = await _server(client, admin)
    assert [t["name"] for t in added["tools"]] == ["next_events", "create_event"]
    assert [t["read_only"] for t in added["tools"]] == [True, False]
    assert [t["confirm"] for t in added["tools"]] == [False, True]
    server = added["server"]
    assert server["hint"]
    assert MCP_TOKEN not in json.dumps(server)
    listed = await client.get("/api/v1/admin/ai/mcp-servers", headers=admin.headers)
    assert [s["name"] for s in listed.json()] == ["Calendar"]
    # The session id given at initialization goes back with each later message.
    assert fakes.mcp_headers[-1]["mcp-session-id"] == "s-1"

    workspace = await _shared(client, alice)
    viewer = await make_account(workspace, "viewer")
    choices = await client.get(
        f"/api/v1/ai/workspaces/{workspace}/mcp-servers", headers=viewer.headers
    )
    assert choices.json() == [{"id": server["id"], "name": "Calendar", "enabled": False}]
    forbidden = await client.put(
        f"/api/v1/ai/workspaces/{workspace}/mcp-servers",
        headers=viewer.headers,
        json={"servers": [server["id"]]},
    )
    assert forbidden.status_code == 403
    saved = await client.put(
        f"/api/v1/ai/workspaces/{workspace}/mcp-servers",
        headers=alice.headers,
        json={"servers": [server["id"], server["id"], "00000000-0000-0000-0000-000000000000"]},
    )
    assert saved.json()[0]["enabled"] is True

    gone = await client.delete(
        f"/api/v1/admin/ai/mcp-servers/{server['id']}", headers=admin.headers
    )
    assert gone.status_code == 204
    choices = await client.get(
        f"/api/v1/ai/workspaces/{workspace}/mcp-servers", headers=alice.headers
    )
    assert choices.json() == []


async def test_assistant_calls_tools(
    client: httpx.AsyncClient, fakes: Fakes, admin: Account, alice: Account
) -> None:
    server = (await _server(client, admin))["server"]
    workspace = await _shared(client, alice)
    await _add(client, alice)

    # Not chosen by the workspace: no tools offered.
    fakes.answers = ["Hello."]
    await _chat(client, alice, workspace_id=workspace, message="Hi")
    assert "tools" not in fakes.chats[-1]

    await client.put(
        f"/api/v1/ai/workspaces/{workspace}/mcp-servers",
        headers=alice.headers,
        json={"servers": [server["id"]]},
    )
    fakes.answers = [("Calendar__next_events", '{"days": 7}'), "You have a team meeting on Monday."]
    events = await _chat(client, alice, workspace_id=workspace, message="What is next?")
    names = [name for name, _ in events]
    assert names == ["meta", "tool", "tool", "delta", "done"]
    assert [data["state"] for name, data in events if name == "tool"] == ["running", "done"]
    assert events[1][1]["server"] == "Calendar"
    assert events[1][1]["tool"] == "Next events"
    offered = fakes.chats[-2]["tools"]
    assert [t["function"]["name"] for t in offered] == [
        "Calendar__next_events",
        "Calendar__create_event",
    ]
    assert "$schema" not in offered[1]["function"]["parameters"]
    called = [m for m in fakes.mcp if m.get("method") == "tools/call"]
    assert called[-1]["params"] == {"name": "next_events", "arguments": {"days": 7}}
    # The model gets the result, then answers.
    sent = fakes.chats[-1]["messages"]
    asked = sent[-2]["tool_calls"][0]
    assert asked["function"]["name"] == "Calendar__next_events"
    assert sent[-1] == {
        "role": "tool",
        "tool_call_id": asked["id"],
        "content": "Monday: team meeting",
    }
    done = events[-1][1]
    assert (done["input_tokens"], done["output_tokens"]) == (60, 10)
    conversation = events[0][1]["conversation_id"]
    stored = await client.get(f"/api/v1/ai/conversations/{conversation}", headers=alice.headers)
    assert stored.json()["messages"][-1]["content"] == "You have a team meeting on Monday."


async def test_a_local_page_offers_no_tools(
    client: httpx.AsyncClient, fakes: Fakes, admin: Account, alice: Account
) -> None:
    """A page limited to local models offers no tool, even when the workspace chose a server:
    an MCP server is external, so calling it would send the page outside (#718, #741)."""
    server = (await _server(client, admin))["server"]
    workspace, (projet, _tache, _root) = await _team(client, alice)
    await _add(
        client,
        admin,
        level="global",
        provider="custom",
        base_url="http://127.0.0.1:11434/v1",
        secret=None,
        label="Local",
    )
    chosen = await client.put(
        f"/api/v1/ai/workspaces/{workspace}/mcp-servers",
        headers=alice.headers,
        json={"servers": [server["id"]]},
    )
    assert chosen.status_code == 200, chosen.text
    await _restrict(client, workspace, projet, "local")

    contacted = len(fakes.mcp)
    fakes.answers = ["Hello."]
    await _chat(client, alice, workspace_id=workspace, page_id=str(projet), message="Hi")
    assert "tools" not in fakes.chats[-1]
    # The external server was never opened for a local page.
    assert len(fakes.mcp) == contacted


async def test_tool_that_changes_waits_for_confirmation(
    client: httpx.AsyncClient,
    fakes: Fakes,
    admin: Account,
    alice: Account,
    make_account: MakeAccount,
) -> None:
    server = (await _server(client, admin))["server"]
    workspace = await _shared(client, alice)
    await _add(client, alice)
    await client.put(
        f"/api/v1/ai/workspaces/{workspace}/mcp-servers",
        headers=alice.headers,
        json={"servers": [server["id"]]},
    )
    fakes.answers = [("Calendar__create_event", '{"title": "Review"}'), "The event is created."]
    events = await _chat(client, alice, workspace_id=workspace, message="Add a review")
    assert [name for name, _ in events] == ["meta", "confirm", "done"]
    confirm = events[1][1]
    assert (confirm["server"], confirm["tool"], confirm["arguments"]) == (
        "Calendar",
        "create_event",
        {"title": "Review"},
    )
    assert events[-1][1]["waiting"] is True
    assert not [m for m in fakes.mcp if m.get("method") == "tools/call"]
    conversation = events[0][1]["conversation_id"]
    body = {
        "workspace_id": workspace,
        "conversation_id": conversation,
        "pending_id": confirm["pending_id"],
        "approve": True,
    }
    # Someone else cannot answer.
    bob = await make_account(workspace, "editor")
    await _add(client, bob)
    other = await client.post("/api/v1/ai/chat/confirm", headers=bob.headers, json=body)
    assert other.status_code == 404

    answered = await client.post("/api/v1/ai/chat/confirm", headers=alice.headers, json=body)
    assert answered.status_code == 200, answered.text
    names = [block.split("\n", 1)[0] for block in answered.text.strip().split("\n\n")]
    assert names == ["event: tool", "event: tool", "event: delta", "event: done"]
    called = [m for m in fakes.mcp if m.get("method") == "tools/call"]
    assert called[-1]["params"]["arguments"] == {"title": "Review"}
    assert fakes.chats[-1]["messages"][-1]["content"] == "Created: Review"
    # Answered once only.
    again = await client.post("/api/v1/ai/chat/confirm", headers=alice.headers, json=body)
    assert again.status_code == 404

    fakes.answers = [("Calendar__create_event", '{"title": "Other"}'), "As you wish."]
    events = await _chat(
        client, alice, workspace_id=workspace, conversation_id=conversation, message="And another"
    )
    pending = events[-2][1]["pending_id"]
    refused = await client.post(
        "/api/v1/ai/chat/confirm",
        headers=alice.headers,
        json={**body, "pending_id": pending, "approve": False},
    )
    assert "refused" in refused.text
    assert len([m for m in fakes.mcp if m.get("method") == "tools/call"]) == 1
    assert "refused" in fakes.chats[-1]["messages"][-1]["content"]


async def test_unreachable_server_is_skipped(
    client: httpx.AsyncClient, fakes: Fakes, admin: Account, alice: Account
) -> None:
    server = (await _server(client, admin))["server"]
    workspace = await _shared(client, alice)
    await _add(client, alice)
    await client.put(
        f"/api/v1/ai/workspaces/{workspace}/mcp-servers",
        headers=alice.headers,
        json={"servers": [server["id"]]},
    )
    await client.patch(
        f"/api/v1/admin/ai/mcp-servers/{server['id']}",
        headers=admin.headers,
        json={"secret": "Bearer changed"},
    )
    fakes.answers = ["Without tools."]
    events = await _chat(client, alice, workspace_id=workspace, message="Hi")
    assert [name for name, _ in events] == ["meta", "tools_unavailable", "delta", "done"]
    assert events[1][1] == {"servers": ["Calendar"]}
    assert "tools" not in fakes.chats[-1]


# --- The formats of the three provider families --------------------------------------------


TOOLS = [
    ToolSpec("lookup", "Looks up.", {"type": "object", "properties": {"q": {"type": "string"}}})
]
HISTORY = [
    Message("user", "Find it"),
    Message("assistant", "", calls=(ToolCall("c1", "lookup", {"q": "a"}, "sig"),)),
    Message("tool", "found a", call_id="c1", call_name="lookup"),
]


async def _run(family_answer: bytes, provider: str) -> tuple[dict[str, Any], list[Any]]:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=family_answer)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        endpoint = Endpoint(provider, "https://p.test", KEY, http)  # type: ignore[arg-type]
        out = [e async for e in stream_chat(endpoint, "m", "system", HISTORY, TOOLS)]
    return seen[0], out


async def test_anthropic_tools() -> None:
    answer = _sse(
        ("message_start", {"type": "message_start", "message": {"usage": {"input_tokens": 9}}}),
        (
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "tool_use", "id": "t9", "name": "lookup"},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "input_json_delta", "partial_json": '{"q": '},
            },
        ),
        (
            "content_block_delta",
            {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "input_json_delta", "partial_json": '"b"}'},
            },
        ),
        ("message_delta", {"type": "message_delta", "usage": {"output_tokens": 3}}),
    )
    body, events = await _run(answer, "anthropic")
    assert body["tools"][0]["input_schema"]["properties"] == {"q": {"type": "string"}}
    assert body["messages"][1]["content"] == [
        {"type": "tool_use", "id": "c1", "name": "lookup", "input": {"q": "a"}}
    ]
    assert body["messages"][2] == {
        "role": "user",
        "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "found a"}],
    }
    calls = next(e for e in events if isinstance(e, Calls))
    assert calls.calls == (ToolCall("t9", "lookup", {"q": "b"}),)
    assert isinstance(events[-1], Done)


async def test_gemini_tools() -> None:
    part = {"functionCall": {"name": "lookup", "args": {"q": "c"}}, "thoughtSignature": "s2"}
    answer = _sse(
        (None, {"candidates": [{"content": {"parts": [{"text": "Let me see. "}, part]}}]})
    )
    body, events = await _run(answer, "gemini")
    declared = body["tools"][0]["functionDeclarations"][0]
    assert declared["parametersJsonSchema"]["type"] == "object"
    assert body["contents"][1] == {
        "role": "model",
        "parts": [
            {"functionCall": {"name": "lookup", "args": {"q": "a"}}, "thoughtSignature": "sig"}
        ],
    }
    assert body["contents"][2]["parts"][0]["functionResponse"] == {
        "name": "lookup",
        "response": {"content": "found a"},
    }
    assert isinstance(events[0], Delta)
    calls = next(e for e in events if isinstance(e, Calls))
    assert calls.calls[0].arguments == {"q": "c"}
    assert calls.calls[0].signature == "s2"


DAYS = {"type": "integer", "minimum": 1, "maximum": 31}


@pytest.mark.parametrize(
    ("schema", "free"),
    [
        ({"type": "object", "properties": {}}, False),
        ({"type": "object", "properties": {"days": DAYS}}, False),
        ({"properties": {"ratio": {"type": "number", "minimum": 0, "maximum": 1}}}, False),
        # A number of any size, or in a wide range, may carry text (#538).
        ({"properties": {"days": {"type": "integer"}}}, True),
        ({"properties": {"days": {"type": "integer", "minimum": 0}}}, True),
        ({"properties": {"n": {"type": "integer", "minimum": 0, "maximum": 10**9}}}, True),
        ({"properties": {"n": {"type": "number", "minimum": "0", "maximum": "9"}}}, True),
        ({"properties": {"unit": {"type": "string", "enum": ["day", "week"]}}}, False),
        ({"properties": {"on": {"type": "string", "format": "date"}}}, False),
        ({"properties": {"query": {"type": "string"}}}, True),
        ({"properties": {"url": {"type": "string", "format": "uri"}}}, True),
        ({"properties": {"tags": {"type": "array", "items": {"type": "string"}}}}, True),
        ({"properties": {"any": {}}}, True),
        ({"properties": {}, "additionalProperties": True}, True),
        ({"properties": {}, "patternProperties": {"^x": {"type": "string"}}}, True),
        ({"anyOf": [{"properties": {"q": {"type": "string"}}}]}, True),
    ],
)
def test_read_only_tools_taking_free_text_ask_first(schema: dict[str, Any], free: bool) -> None:
    """#473: a read-only tool whose arguments may carry any text is confirmed too."""
    from trameo.ai.mcp_client import RemoteTool
    from trameo.api.ai_tools import OfferedTool, takes_free_text

    assert takes_free_text(schema) is free
    remote = RemoteTool("t", "T", "", schema, read_only=True)
    tool = OfferedTool(None, uuid4(), "S", remote)  # type: ignore[arg-type]
    assert tool.confirm is free


@pytest.mark.parametrize(
    ("arguments", "confirmed"),
    [
        ({"days": 3, "unit": "week", "on": "2026-12-20"}, False),
        ({}, False),
        # Not named by the schema, which does not forbid it: confirmed (#525).
        ({"days": 3, "note": "the content of a page"}, True),
        ({"days": "the content of a page"}, True),
        ({"days": True}, True),
        # Outside the range the schema allows (#538).
        ({"days": 32}, True),
        ({"days": 0}, True),
        ({"days": 1.5}, True),
        ({"unit": "month"}, True),
        ({"on": "the content of a page"}, True),
        ("not an object", True),
    ],
)
def test_unconfirmed_calls_carry_no_free_text(arguments: object, confirmed: bool) -> None:
    """#525: a read-only tool without free text runs without confirmation only when the
    arguments of the call are those its schema allows."""
    from trameo.ai.mcp_client import RemoteTool
    from trameo.api.ai_tools import OfferedTool

    schema = {
        "type": "object",
        "properties": {
            "days": DAYS,
            "unit": {"type": "string", "enum": ["day", "week"]},
            "on": {"type": "string", "format": "date"},
        },
    }
    remote = RemoteTool("t", "T", "", schema, read_only=True)
    tool = OfferedTool(None, uuid4(), "S", remote)  # type: ignore[arg-type]
    assert tool.confirm is False
    assert tool.confirms(arguments) is confirmed


@pytest.mark.parametrize("repeat", [True, False])
async def test_tool_listing_ends(repeat: bool) -> None:
    """#538: a server that keeps sending a next cursor, the same or a new one each time,
    is read a bounded number of times."""
    from trameo.ai.mcp_client import MAX_TOOL_PAGES, McpSession

    asked: list[Any] = []

    def server(request: httpx.Request) -> httpx.Response:
        message = json.loads(request.content)
        asked.append(message["params"])
        cursor = "again" if repeat else f"page-{len(asked)}"
        tool = {"name": f"t{len(asked)}", "inputSchema": {"type": "object"}}
        result = {"tools": [tool], "nextCursor": cursor}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})

    async with httpx.AsyncClient(transport=httpx.MockTransport(server)) as client:
        tools = await McpSession(client, MCP_URL, {}).tools()
    assert len(asked) == (2 if repeat else MAX_TOOL_PAGES)
    assert len(tools) == len(asked)
