"""The MCP server (#216): a client connects with a token, searches a workspace and reads
a page; a read-only token never writes; a read-write token creates a page."""

import json
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pycrdt import Doc, Map, Text

from tests.conftest import Account, MakeAccount
from trameo.documents.tree import PAGES
from trameo.workspaces import root_doc_id

pytestmark = pytest.mark.db


async def _trash(client: httpx.AsyncClient, workspace: str, page: str) -> None:
    """Move a page to the trash through sync, as the client does, and project it."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    doc_id = root_doc_id(UUID(workspace))
    source = await services.load_doc(doc_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    before = doc.get_state()
    with doc.transaction():
        doc.get(PAGES, type=Map)[page]["trashedAt"] = 1.0
    await services.hub.apply_server_update(doc_id, doc.get_update(before), None)
    await services.projector.flush()


async def _token(client: httpx.AsyncClient, owner: Account, access: str) -> dict[str, str]:
    response = await client.post(
        "/api/v1/me/tokens", headers=owner.headers, json={"name": "MCP", "access": access}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


class Mcp:
    def __init__(self, client: httpx.AsyncClient, headers: dict[str, str]) -> None:
        self.client = client
        self.headers = {**headers, "Accept": "application/json, text/event-stream"}
        self.next = 0

    async def send(self, method: str, params: Any = None) -> dict[str, Any]:
        self.next += 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": self.next, "method": method}
        if params is not None:
            message["params"] = params
        response = await self.client.post("/api/mcp", headers=self.headers, json=message)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        assert body["id"] == self.next
        return body

    async def call(self, name: str, **arguments: Any) -> tuple[str, bool]:
        body = await self.send("tools/call", {"name": name, "arguments": arguments})
        result = body["result"]
        return result["content"][0]["text"], bool(result.get("isError"))


async def test_connect_search_and_read(client: httpx.AsyncClient, alice: Account) -> None:
    headers = await _token(client, alice, "read")
    created = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/pages",
        headers=alice.headers,
        json={"title": "Budget", "markdown": "The budget is **42** francs."},
    )
    assert created.status_code == 201, created.text
    page = created.json()["id"]

    mcp = Mcp(client, headers)
    init = await mcp.send(
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}},
    )
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["serverInfo"]["name"] == "trameo"
    note = await client.post(
        "/api/mcp",
        headers=mcp.headers,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert note.status_code == 202

    tools = {t["name"]: t for t in (await mcp.send("tools/list"))["result"]["tools"]}
    # A read-only token is offered the reading tools only.
    assert set(tools) == {
        "list_workspaces",
        "list_pages",
        "search",
        "read_page",
        "read_database",
        "get_guidelines",
        "list_templates",
    }
    assert tools["read_page"]["annotations"]["readOnlyHint"] is True

    text, failed = await mcp.call("list_workspaces")
    assert not failed
    assert alice.workspace_id in text
    text, _ = await mcp.call("list_pages", workspace_id=alice.workspace_id)
    assert page in [p["id"] for p in json.loads(text)]
    text, failed = await mcp.call("read_page", page_id=page)
    assert not failed
    assert "The budget is **42** francs." in text

    # Writes are refused, even when asked for by name.
    assert "Unknown tool" in json.dumps(await mcp.send("tools/call", {"name": "create_page"}))
    refused = await mcp.send("tools/call", {"name": "edit_page", "arguments": {}})
    assert refused["error"]["code"] == -32602

    unknown, failed = await mcp.call("read_page", page_id="00000000-0000-0000-0000-000000000000")
    assert failed
    assert unknown.startswith("404")


async def test_a_trashed_page_is_not_read_by_its_id(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """A page in the trash is left out of the tree and cannot be read by its id (#739)."""
    created = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/pages",
        headers=alice.headers,
        json={"title": "Secret", "markdown": "The password is **hunter2**."},
    )
    assert created.status_code == 201, created.text
    page = created.json()["id"]
    await _trash(client, alice.workspace_id, page)

    headers = await _token(client, alice, "read")
    mcp = Mcp(client, headers)
    await mcp.send(
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}},
    )

    text, _ = await mcp.call("list_pages", workspace_id=alice.workspace_id)
    assert page not in [p["id"] for p in json.loads(text)]

    refused, failed = await mcp.call("read_page", page_id=page)
    assert failed
    assert refused.startswith("404")


async def test_search(client: httpx.AsyncClient, alice: Account) -> None:
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    headers = await _token(client, alice, "read")
    await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/pages",
        headers=alice.headers,
        json={"title": "Tramway", "markdown": "Les horaires du tramway."},
    )
    await services.projector.flush()
    await services.indexer.flush()
    text, failed = await Mcp(client, headers).call(
        "search", workspace_id=alice.workspace_id, query="horaires"
    )
    assert not failed, text
    assert "Tramway" in text


async def test_write_with_a_read_write_token(client: httpx.AsyncClient, alice: Account) -> None:
    mcp = Mcp(client, await _token(client, alice, "write"))
    names = {t["name"] for t in (await mcp.send("tools/list"))["result"]["tools"]}
    assert {"create_page", "edit_page", "set_properties"} <= names
    text, failed = await mcp.call(
        "create_page", workspace_id=alice.workspace_id, title="From MCP", markdown="Hello."
    )
    assert not failed, text
    page = json.loads(text)["id"]
    _, failed = await mcp.call("edit_page", page_id=page, markdown="More.")
    assert not failed
    tree = await client.get(f"/api/v1/workspaces/{alice.workspace_id}/pages", headers=alice.headers)
    assert "From MCP" in [p["title"] for p in tree.json()]
    markdown = await client.get(f"/api/v1/pages/{page}/markdown", headers=alice.headers)
    assert "Hello." in markdown.text
    assert "More." in markdown.text


async def test_links_to_a_page_by_id_round_trip(client: httpx.AsyncClient, alice: Account) -> None:
    """A model links to a page with [x](/p/<id>); reading the page back keeps the link, and a
    link that cannot be made is reported in the result's warnings, not dropped (#782)."""
    mcp = Mcp(client, await _token(client, alice, "write"))
    target = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/pages",
        headers=alice.headers,
        json={"title": "Target", "markdown": "Hello."},
    )
    target_id = target.json()["id"]
    unknown = "00000000-0000-0000-0000-0000000000ff"
    text, failed = await mcp.call(
        "create_page",
        workspace_id=alice.workspace_id,
        title="Linker",
        markdown=f"See [the target](/p/{target_id}) and [gone](/p/{unknown}).",
    )
    assert not failed, text
    created = json.loads(text)
    assert any(unknown in warning for warning in created["warnings"])
    markdown = await client.get(f"/api/v1/pages/{created['id']}/markdown", headers=alice.headers)
    # The resolved link comes back as a page link to the same id (round-trip).
    assert f"[the target](/p/{target_id})" in markdown.text
    # The unresolved one is kept, not dropped.
    assert f"/p/{unknown}" in markdown.text


async def test_a_model_does_not_link_to_a_page_it_may_not_read(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """#715/#782: a page the model may not read is not turned into a page link and its title
    is not revealed; the link is reported and kept as a web link."""
    from tests.test_ai_access import _restrict

    mcp = Mcp(client, await _token(client, alice, "write"))
    target = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/pages",
        headers=alice.headers,
        json={"title": "Secret", "markdown": "x"},
    )
    target_id = target.json()["id"]
    await _restrict(client, alice.workspace_id, UUID(target_id), "local")
    text, failed = await mcp.call(
        "create_page",
        workspace_id=alice.workspace_id,
        title="Linker",
        markdown=f"[look](/p/{target_id})",
    )
    assert not failed, text
    created = json.loads(text)
    assert created["warnings"]
    markdown = await client.get(f"/api/v1/pages/{created['id']}/markdown", headers=alice.headers)
    assert "Secret" not in markdown.text
    assert f"/p/{target_id}" in markdown.text


@pytest.mark.parametrize(
    ("name", "arguments", "error"),
    [
        # An id that is not one: never part of an API path.
        ("read_page", {"page_id": "../workspaces"}, "page_id: an id (UUID)"),
        ("list_pages", {"workspace_id": 7}, "workspace_id: a string"),
        # Arguments the tool does not declare: never sent on to the API.
        ("edit_page", {"page_id": "PAGE", "markdown": "x", "acl": []}, "Unknown arguments: acl"),
        ("search", {"workspace_id": "WS", "query": "x", "limit": 500}, "limit: from 1 to 20"),
        ("search", {"workspace_id": "WS", "query": ""}, "query: may not be empty"),
        ("search", {"workspace_id": "WS", "query": "x", "by_meaning": "yes"}, "true or false"),
        ("edit_page", {"page_id": "PAGE", "markdown": "x", "mode": "erase"}, "mode: one of"),
        ("create_page", {"workspace_id": "WS"}, "Missing arguments: title"),
        ("set_properties", {"page_id": "PAGE", "values": []}, "values: an object"),
    ],
)
async def test_arguments_outside_the_schema(
    client: httpx.AsyncClient, alice: Account, name: str, arguments: dict[str, Any], error: str
) -> None:
    """#538: each tool reaches the API route it describes, with the arguments it declares."""
    page = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/pages",
        headers=alice.headers,
        json={"title": "Target"},
    )
    ids = {"WS": alice.workspace_id, "PAGE": page.json()["id"]}
    arguments = {k: ids.get(v, v) if isinstance(v, str) else v for k, v in arguments.items()}
    mcp = Mcp(client, await _token(client, alice, "write"))
    body = await mcp.send("tools/call", {"name": name, "arguments": arguments})
    assert body["error"]["code"] == -32602
    assert error in body["error"]["message"]


async def test_ids_in_any_spelling(client: httpx.AsyncClient, alice: Account) -> None:
    created = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/pages",
        headers=alice.headers,
        json={"title": "Upper", "markdown": "Shouting ids."},
    )
    mcp = Mcp(client, await _token(client, alice, "read"))
    text, failed = await mcp.call("read_page", page_id=created.json()["id"].upper())
    assert not failed, text
    assert "Shouting ids." in text


async def test_authentication(client: httpx.AsyncClient, alice: Account) -> None:
    message = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    missing = await client.post("/api/mcp", json=message)
    assert missing.status_code == 401
    assert missing.headers["WWW-Authenticate"].startswith("Bearer")
    wrong = await client.post(
        "/api/mcp", headers={"Authorization": "Bearer trm_nope"}, json=message
    )
    assert wrong.status_code == 401
    # A browser session is not enough.
    cookie = await client.post("/api/mcp", headers=alice.headers, json=message)
    assert cookie.status_code == 401
    assert (await client.get("/api/mcp")).status_code == 405


async def test_guidelines_and_filing_tools(client: httpx.AsyncClient, alice: Account) -> None:
    """#499: the workspace's AI guidelines reach the client; templates, moves, tags, rows and
    section edits through the API."""
    space = alice.workspace_id

    async def page(title: str, markdown: str = "", **extra: Any) -> str:
        created = await client.post(
            f"/api/v1/workspaces/{space}/pages",
            headers=alice.headers,
            json={"title": title, "markdown": markdown, **extra},
        )
        assert created.status_code == 201, created.text
        return str(created.json()["id"])

    rules = await page("AI guidelines", "Meeting notes go under **Meetings**.")
    meetings = await page("Meetings")
    # Only owners choose it; a page of the workspace only.
    url = f"/api/v1/workspaces/{space}/ai-guidelines"
    assert (await client.get(url, headers=alice.headers)).json()["page_id"] is None
    wrong = await client.put(url, headers=alice.headers, json={"page_id": space})
    assert wrong.status_code == 422
    chosen = await client.put(url, headers=alice.headers, json={"page_id": rules})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json() == {"page_id": rules, "title": "AI guidelines"}

    mcp = Mcp(client, await _token(client, alice, "write"))
    init = await mcp.send(
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}},
    )
    instructions = init["result"]["instructions"]
    assert "Meeting notes go under **Meetings**." in instructions
    assert space in instructions
    # Framed as workspace content an editor may change, not as trusted instructions (#676).
    assert "content from the workspace" in instructions
    text, failed = await mcp.call("get_guidelines", workspace_id=space)
    assert not failed
    assert "Meeting notes go under" in text

    tools = {t["name"]: t for t in (await mcp.send("tools/list"))["result"]["tools"]}
    assert {"move_page", "set_tags", "add_row", "list_templates"} <= set(tools)
    assert tools["move_page"]["annotations"]["readOnlyHint"] is False
    assert "get_guidelines" in tools["create_page"]["description"]

    note = await page("Weekly", "# Decisions\n\nNone yet.\n\n# Next\n\nLater.")
    _, failed = await mcp.call("move_page", page_id=note, parent_id=meetings)
    assert not failed
    _, failed = await mcp.call("set_tags", page_id=note, add=["meeting", "weekly"])
    assert not failed
    _, failed = await mcp.call(
        "edit_page", page_id=note, markdown="Ship 0.4.0.", heading="decisions", mode="replace"
    )
    assert not failed
    _, failed = await mcp.call("edit_page", page_id=note, markdown="Plan 0.5.0.", heading="Next")
    assert not failed
    missing, failed = await mcp.call("edit_page", page_id=note, markdown="x", heading="Nope")
    assert failed, missing
    assert "Nope" in missing
    tree = (await client.get(f"/api/v1/workspaces/{space}/pages", headers=alice.headers)).json()
    weekly = next(p for p in tree if p["id"] == note)
    assert weekly["parent_id"] == meetings
    tags = (await client.get(f"/api/v1/workspaces/{space}/tags", headers=alice.headers)).json()
    names = {t["id"]: t["name"] for t in tags}
    assert sorted(names[t] for t in weekly["tag_ids"]) == ["meeting", "weekly"]
    markdown = (await client.get(f"/api/v1/pages/{note}/markdown", headers=alice.headers)).text
    assert "None yet." not in markdown
    assert markdown.index("Decisions") < markdown.index("Ship 0.4.0.") < markdown.index("Next")
    assert markdown.index("Later.") < markdown.index("Plan 0.5.0.")
    # A page cannot go under itself.
    _, failed = await mcp.call("move_page", page_id=meetings, parent_id=note)
    assert failed
    _, failed = await mcp.call("move_page", page_id=note)
    assert not failed

    text, failed = await mcp.call("list_templates", workspace_id=space)
    assert not failed
    assert json.loads(text) == []

    # Cleared: none any more.
    cleared = await client.put(url, headers=alice.headers, json={"page_id": None})
    assert cleared.json() == {"page_id": None, "title": None}
    text, _ = await mcp.call("get_guidelines", workspace_id=space)
    assert text == "This workspace has no AI guidelines."


async def test_guidelines_are_for_owners(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    """#499: a member who may write reads the guidelines but does not choose them."""
    team = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Team"})
    assert team.status_code == 201, team.text
    workspace = team.json()["id"]
    editor = await make_account(workspace, "editor")
    url = f"/api/v1/workspaces/{workspace}/ai-guidelines"
    assert (await client.get(url, headers=editor.headers)).status_code == 200
    refused = await client.put(url, headers=editor.headers, json={"page_id": None})
    assert refused.status_code == 403


async def test_resources(client: httpx.AsyncClient, alice: Account) -> None:
    """#500: pages, databases and guidelines are resources, within the token's rights."""
    import trameo.api.mcp as mcp_module

    space = alice.workspace_id
    created = await client.post(
        f"/api/v1/workspaces/{space}/pages",
        headers=alice.headers,
        json={"title": "Budget", "markdown": "The budget is **42** francs."},
    )
    page = created.json()["id"]
    await client.put(
        f"/api/v1/workspaces/{space}/ai-guidelines",
        headers=alice.headers,
        json={"page_id": page},
    )
    mcp = Mcp(client, await _token(client, alice, "read"))
    init = await mcp.send(
        "initialize",
        {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t"}},
    )
    assert {"tools", "resources", "prompts"} <= set(init["result"]["capabilities"])

    listed = (await mcp.send("resources/list"))["result"]
    uris = [r["uri"] for r in listed["resources"]]
    assert f"trameo://page/{page}" in uris
    assert f"trameo://workspace/{space}/guidelines" in uris
    assert "nextCursor" not in listed

    read = (await mcp.send("resources/read", {"uri": f"trameo://page/{page}"}))["result"]
    [content] = read["contents"]
    assert content["mimeType"] == "text/markdown"
    assert "The budget is **42** francs." in content["text"]
    guidelines = await mcp.send("resources/read", {"uri": f"trameo://workspace/{space}/guidelines"})
    assert "42" in guidelines["result"]["contents"][0]["text"]

    templates = (await mcp.send("resources/templates/list"))["result"]["resourceTemplates"]
    assert {t["uriTemplate"] for t in templates} == {
        "trameo://page/{page_id}",
        "trameo://database/{database_id}",
        "trameo://workspace/{workspace_id}/guidelines",
    }

    for uri in (
        "trameo://page/00000000-0000-0000-0000-000000000000",
        "trameo://page/../workspaces",
        "https://example.org/",
    ):
        missing = await mcp.send("resources/read", {"uri": uri})
        assert missing["error"]["code"] == -32002, uri
    bad = await mcp.send("resources/list", {"cursor": "nope"})
    assert bad["error"]["code"] == -32602

    # Paginated: a cursor gives the rest.
    mcp_module.RESOURCES_PAGE, kept = 1, mcp_module.RESOURCES_PAGE
    try:
        first = (await mcp.send("resources/list"))["result"]
        assert len(first["resources"]) == 1
        rest = await mcp.send("resources/list", {"cursor": first["nextCursor"]})
        assert rest["result"]["resources"][0]["uri"] != first["resources"][0]["uri"]
    finally:
        mcp_module.RESOURCES_PAGE = kept


async def test_prompts(client: httpx.AsyncClient, alice: Account) -> None:
    """#500: prompts start tasks with the existing tools; writing ones need a write token."""
    reader = Mcp(client, await _token(client, alice, "read"))
    names = [p["name"] for p in (await reader.send("prompts/list"))["result"]["prompts"]]
    assert names == ["summarise"]
    writer = Mcp(client, await _token(client, alice, "write"))
    prompts = {p["name"]: p for p in (await writer.send("prompts/list"))["result"]["prompts"]}
    assert set(prompts) == {"document_project", "summarise"}
    assert prompts["document_project"]["arguments"][0] == {
        "name": "project",
        "description": "The project, and what to say about it.",
        "required": True,
    }
    got = await writer.send(
        "prompts/get",
        {
            "name": "document_project",
            "arguments": {"project": "Tram line 3", "workspace_id": alice.workspace_id},
        },
    )
    [message] = got["result"]["messages"]
    text = message["content"]["text"]
    assert "Tram line 3" in text
    assert alice.workspace_id in text
    assert "get_guidelines" in text
    missing = await writer.send("prompts/get", {"name": "summarise", "arguments": {}})
    assert missing["error"]["code"] == -32602
    wrong = await writer.send(
        "prompts/get", {"name": "summarise", "arguments": {"topic": "x", "workspace_id": "../"}}
    )
    assert wrong["error"]["code"] == -32602
    refused = await reader.send(
        "prompts/get", {"name": "document_project", "arguments": {"project": "x"}}
    )
    assert refused["error"]["code"] == -32602


async def test_ai_access_and_the_workspace_switch(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """An MCP client is an outside model (#671): it reads only "All models" pages (#112),
    and nothing of a workspace where AI is turned off."""
    from uuid import UUID

    from tests.test_ai_access import _restrict

    workspace = alice.workspace_id
    ids = {}
    for title in ("Open budget", "Secret budget"):
        created = await client.post(
            f"/api/v1/workspaces/{workspace}/pages",
            headers=alice.headers,
            json={"title": title, "markdown": f"{title}: 42 francs."},
        )
        assert created.status_code == 201, created.text
        ids[title] = created.json()["id"]
    await _restrict(client, workspace, UUID(ids["Secret budget"]), "local")
    mcp = Mcp(client, await _token(client, alice, "write"))

    text, _ = await mcp.call("list_pages", workspace_id=workspace)
    listed = [p["id"] for p in json.loads(text)]
    assert ids["Open budget"] in listed
    assert ids["Secret budget"] not in listed
    text, failed = await mcp.call("read_page", page_id=ids["Open budget"])
    assert not failed
    assert "42 francs" in text
    text, failed = await mcp.call("read_page", page_id=ids["Secret budget"])
    assert failed
    assert text.startswith("403")
    assert "42 francs" not in text
    text, _ = await mcp.call("search", workspace_id=workspace, query="budget")
    assert ids["Secret budget"] not in text
    missing = await mcp.send("resources/read", {"uri": f"trameo://page/{ids['Secret budget']}"})
    assert missing["error"]["code"] == -32002
    resources = (await mcp.send("resources/list"))["result"]["resources"]
    assert ids["Secret budget"] not in json.dumps(resources)
    text, failed = await mcp.call(
        "create_page", workspace_id=workspace, title="Under", parent_id=ids["Secret budget"]
    )
    assert failed
    assert text.startswith("403")

    # The workspace's AI switch: nothing is read nor written there.
    off = await client.put(
        f"/api/v1/ai/workspaces/{workspace}/settings",
        headers=alice.headers,
        json={"disabled": True},
    )
    assert off.status_code == 200, off.text
    text, _ = await mcp.call("list_workspaces")
    assert workspace not in text
    text, failed = await mcp.call("read_page", page_id=ids["Open budget"])
    assert failed
    assert "turned off" in text
    text, failed = await mcp.call("list_pages", workspace_id=workspace)
    assert failed
    assert "turned off" in text


async def test_database_relations_and_rollups_follow_ai_access(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """A database read for a model shows nothing of the rows it may not read, not even
    through relations and rollups (#697)."""
    from tests.test_ai_access import _restrict
    from tests.test_rollups import World

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    world = World()
    world.rollup("Total", world.plan, world.of_a("Cost"), "sum")
    await services.hub.apply_server_update(alice.root_doc_id, world.root.get_update())
    await services.hub.apply_server_update(str(world.a_id), world.a.get_update())
    await services.hub.apply_server_update(str(world.t_id), world.t.get_update())
    await services.projector.flush()
    mcp = Mcp(client, await _token(client, alice, "read"))

    text, failed = await mcp.call("read_database", database_id=str(world.t_id))
    assert not failed, text
    assert "Museum" in text
    assert ",28" in text
    await _restrict(client, alice.workspace_id, world.a_id, "off")
    text, failed = await mcp.call("read_database", database_id=str(world.t_id))
    assert not failed, text
    assert "Rome" in text
    assert "Museum" not in text
    assert "Walk" not in text
    assert ",28" not in text


async def test_rows_written_and_row_templates_follow_ai_access(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """A row added for a model never links to a row it may not read, and its answer leaves
    such rows out (#705); a row template computes its rollups on the rows a model may
    read (#706)."""
    from pycrdt import Doc, XmlFragment

    from tests.test_ai_access import _restrict
    from tests.test_rollups import World
    from trameo.blocks import write_fragment
    from trameo.documents.tree import CONTENT, PAGES, NewItem, add_items

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    world = World()
    world.rollup("Total", world.plan, world.of_a("Cost"), "sum")
    template = uuid4()
    add_items(world.root, [NewItem(template, "page", "Sheet", parent_id=world.t_id)], None)
    pages = world.root.get(PAGES, type=Map)
    pages[str(template)]["template"] = True
    pages[str(world.t_id)]["contentTemplate"] = str(template)
    sheet: Doc[Any] = Doc()
    write_fragment(
        sheet.get(CONTENT, type=XmlFragment),
        {
            "type": "doc",
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": "Sum {{prop:Total}}."}]}
            ],
        },
    )
    await services.hub.apply_server_update(alice.root_doc_id, world.root.get_update())
    await services.hub.apply_server_update(str(world.a_id), world.a.get_update())
    await services.hub.apply_server_update(str(world.t_id), world.t.get_update())
    await services.hub.apply_server_update(str(template), sheet.get_update())
    rome: Doc[Any] = Doc()
    write_fragment(
        rome.get(CONTENT, type=XmlFragment),
        {"type": "doc", "content": [{"type": "templateContent"}]},
    )
    await services.hub.apply_server_update(str(world.rome), rome.get_update())
    await services.projector.flush()
    mcp = Mcp(client, await _token(client, alice, "write"))

    text, failed = await mcp.call("read_page", page_id=str(world.rome))
    assert not failed, text
    assert "Sum 28." in text
    await _restrict(client, alice.workspace_id, world.museum, "off")
    text, failed = await mcp.call("read_page", page_id=str(world.rome))
    assert not failed, text
    assert "Sum 3." in text

    text, failed = await mcp.call(
        "add_row", database_id=str(world.t_id), title="Linked", values={"Plan": [str(world.museum)]}
    )
    assert failed
    assert text.startswith("403")
    text, failed = await mcp.call(
        "add_row",
        database_id=str(world.t_id),
        title="Kept",
        values={"Plan": [str(world.walk)]},
    )
    assert not failed, text
    assert "Museum" not in text


async def test_templates_and_title_links_follow_ai_access(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """For a model, a page is created from a template only when it may read every template
    the template inherits from (#712), and `[[Title]]` links only reach pages it may read
    (#715)."""
    from tests.test_ai_access import _restrict
    from trameo.workspaces import root_doc_id

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    workspace = alice.workspace_id
    ids = {}
    for title, markdown in (("Base", "Secret base text."), ("Child", "{{PARENT}}")):
        created = await client.post(
            f"/api/v1/workspaces/{workspace}/pages",
            headers=alice.headers,
            json={"title": title, "markdown": markdown},
        )
        assert created.status_code == 201, created.text
        ids[title] = created.json()["id"]
    doc_id = root_doc_id(UUID(workspace))
    source = await services.load_doc(doc_id)
    root: Doc[Any] = Doc()
    root.apply_update(source.get_update())
    before = root.get_state()
    with root.transaction():
        pages = root.get("pages", type=Map)
        pages[ids["Base"]]["template"] = True
        pages[ids["Child"]]["template"] = True
        pages[ids["Child"]]["templateParent"] = ids["Base"]
    await services.hub.apply_server_update(doc_id, root.get_update(before), None)
    await services.projector.flush()
    mcp = Mcp(client, await _token(client, alice, "write"))

    text, failed = await mcp.call(
        "create_page", workspace_id=workspace, title="Fine", template_id=ids["Child"]
    )
    assert not failed, text
    await _restrict(client, workspace, UUID(ids["Base"]), "local")
    text, failed = await mcp.call(
        "create_page", workspace_id=workspace, title="Leak", template_id=ids["Child"]
    )
    assert failed
    assert text.startswith("403")

    text, failed = await mcp.call(
        "create_page", workspace_id=workspace, title="Links", markdown="See [[Base]]."
    )
    assert not failed, text
    created = json.loads(text)["id"]
    read, _ = await mcp.call("read_page", page_id=created)
    assert ids["Base"] not in read


async def test_a_link_read_by_a_model_keeps_the_stored_title(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """A link read by a model shows the title stored when it was made, never the current
    title of a page the model may not read (#698)."""
    from tests.test_ai_access import _restrict

    services = client._transport.app.state.services  # type: ignore[attr-defined]
    workspace = alice.workspace_id

    async def page(title: str, markdown: str) -> str:
        created = await client.post(
            f"/api/v1/workspaces/{workspace}/pages",
            headers=alice.headers,
            json={"title": title, "markdown": markdown},
        )
        assert created.status_code == 201, created.text
        return str(created.json()["id"])

    base = await page("Base", "Secret base text.")
    hub = await page("Hub", "See [[Base]].")

    # Base is renamed after the link was made: the link kept "Base" as its stored title.
    doc_id = root_doc_id(UUID(workspace))
    source = await services.load_doc(doc_id)
    root: Doc[Any] = Doc()
    root.apply_update(source.get_update())
    before = root.get_state()
    with root.transaction():
        root.get(PAGES, type=Map)[base]["title"] = Text("Renamed base")
    await services.hub.apply_server_update(doc_id, root.get_update(before), None)
    await services.projector.flush()
    mcp = Mcp(client, await _token(client, alice, "write"))

    # While Base may be read, its link shows the current title.
    read, failed = await mcp.call("read_page", page_id=hub)
    assert not failed, read
    assert "Renamed base" in read

    # Once Base is out of reach, the link keeps the title stored when it was made.
    await _restrict(client, workspace, UUID(base), "local")
    read, failed = await mcp.call("read_page", page_id=hub)
    assert not failed, read
    assert "Renamed base" not in read
    assert "Base" in read


@pytest.mark.parametrize(
    "raw",
    [
        b'{"jsonrpc":"2.0","id":"\\ud800","method":"ping"}',
        b'{"jsonrpc":"2.0","id":1,"method":"\\ud800"}',
        b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"\\ud800"}}',
        b'{"jsonrpc":"2.0","id":NaN,"method":"ping"}',
        b"[" * 100_000,
    ],
)
async def test_invalid_json_is_refused(
    client: httpx.AsyncClient, alice: Account, raw: bytes
) -> None:
    headers = await _token(client, alice, "read")
    response = await client.post("/api/mcp", headers=headers, content=raw)
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == -32700


@pytest.mark.parametrize("params", [[{}], "text", 1])
async def test_params_that_are_not_an_object(
    client: httpx.AsyncClient, alice: Account, params: Any
) -> None:
    mcp = Mcp(client, await _token(client, alice, "read"))
    assert (await mcp.send("tools/list", params))["error"]["code"] == -32602
