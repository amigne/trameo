"""The MCP server (#216): external AI tools search, read and write a workspace through
the Model Context Protocol, at `/api/mcp` (Streamable HTTP transport, stateless: each POST
carries one JSON-RPC message and gets a JSON answer).

A personal access token authenticates the client (ADR 0037). Each tool is one call of the
public API (ADR 0045) made with that token: the same rights, the same limits, the same
history. A read-only token is offered the reading tools only, and the API refuses its
writes anyway.

A workspace's AI guidelines (#499) are given in `initialize`'s instructions and by
`get_guidelines`; the writing tools ask the model to follow them."""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import APIRouter, Request, Response, status
from fastapi.responses import JSONResponse

from trameo import __version__
from trameo.api.security import bearer_token, services_of

router = APIRouter()

# The protocol versions understood, the newest last.
VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
MAX_BODY = 2_000_000
# The guidelines given in `initialize`, all workspaces together (#499); the rest through
# `get_guidelines`.
MAX_GUIDELINES = 8_000
GENERAL = (
    "Trameo is a note-taking application. Find the workspace with list_workspaces, its "
    "pages with list_pages or search, then read them with read_page. Pages are written in "
    "Markdown. Before writing in a workspace, follow its guidelines (get_guidelines): where "
    "to file pages, their format, the templates (list_templates) and properties to use."
)
FOLLOW = " Follow the workspace's guidelines first (get_guidelines)."

Api = Callable[..., Awaitable[httpx.Response]]


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    title: str
    description: str
    properties: dict[str, Any]
    required: tuple[str, ...]
    writes: bool
    call: Callable[[Api, dict[str, Any]], Awaitable[str]]

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": {
                "type": "object",
                "properties": self.properties,
                "required": list(self.required),
                "additionalProperties": False,
            },
            "annotations": {
                "readOnlyHint": not self.writes,
                "destructiveHint": self.name == "edit_page",
                "openWorldHint": False,
            },
        }


class ToolFailed(Exception):
    """The API refused the call: the message goes back to the model."""


def _id(description: str) -> dict[str, Any]:
    return {"type": "string", "format": "uuid", "description": description}


async def _json(response: httpx.Response) -> Any:
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise ToolFailed(f"{response.status_code}: {detail}")
    return response.json()


async def _text(response: httpx.Response) -> str:
    if response.status_code >= 400:
        await _json(response)
    return response.text


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1)


async def _workspaces(api: Api, args: dict[str, Any]) -> str:
    spaces = await _json(await api("GET", "/api/v1/workspaces", None))
    return _dump([{k: w.get(k) for k in ("id", "name", "role")} for w in spaces])


async def _tree(api: Api, args: dict[str, Any]) -> str:
    workspace = args["workspace_id"]
    pages = await _json(await api("GET", f"/api/v1/workspaces/{workspace}/pages", None))
    tags = {
        t["id"]: t["name"]
        for t in await _json(await api("GET", f"/api/v1/workspaces/{workspace}/tags", None))
    }
    return _dump(
        [
            {
                "id": p["id"],
                "kind": p["kind"],
                "title": p["title"],
                "parent_id": p["parent_id"],
                "tags": [tags[t] for t in p.get("tag_ids", []) if t in tags],
            }
            for p in pages
            if p.get("trashed_at") is None
        ]
    )


async def _search(api: Api, args: dict[str, Any]) -> str:
    params = {"workspace_id": args["workspace_id"], "q": args["query"]}
    if "limit" in args:
        params["limit"] = args["limit"]
    path = "/api/v1/search/semantic" if args.get("by_meaning") else "/api/v1/search"
    return _dump(await _json(await api("GET", path, None, params)))


async def _read_page(api: Api, args: dict[str, Any]) -> str:
    return await _text(await api("GET", f"/api/v1/pages/{args['page_id']}/markdown", None))


async def _read_database(api: Api, args: dict[str, Any]) -> str:
    return (await _text(await api("GET", f"/api/v1/pages/{args['database_id']}/csv", None))).lstrip(
        "﻿"
    )


def _body(args: dict[str, Any], *names: str) -> dict[str, Any]:
    """The request body: the named arguments given, and nothing else."""
    return {name: args[name] for name in names if name in args}


async def _create_page(api: Api, args: dict[str, Any]) -> str:
    workspace = args["workspace_id"]
    body = _body(args, "title", "parent_id", "template_id", "markdown", "properties")
    created = await _json(await api("POST", f"/api/v1/workspaces/{workspace}/pages", body))
    return _dump(created)


async def _edit_page(api: Api, args: dict[str, Any]) -> str:
    page = args["page_id"]
    body = _body(args, "markdown", "mode", "heading")
    return _dump(await _json(await api("POST", f"/api/v1/pages/{page}/content", body)))


async def _guidelines_text(api: Api, workspace: str) -> str | None:
    found = await _json(await api("GET", f"/api/v1/workspaces/{workspace}/ai-guidelines", None))
    page = found.get("page_id")
    if not page:
        return None
    return await _text(await api("GET", f"/api/v1/pages/{page}/markdown", None))


async def _get_guidelines(api: Api, args: dict[str, Any]) -> str:
    text = await _guidelines_text(api, args["workspace_id"])
    return text if text is not None else "This workspace has no AI guidelines."


async def _templates(api: Api, args: dict[str, Any]) -> str:
    workspace = args["workspace_id"]
    return _dump(await _json(await api("GET", f"/api/v1/workspaces/{workspace}/templates", None)))


async def _move_page(api: Api, args: dict[str, Any]) -> str:
    body = {"parent_id": args.get("parent_id")}
    return _dump(await _json(await api("POST", f"/api/v1/pages/{args['page_id']}/move", body)))


async def _set_tags(api: Api, args: dict[str, Any]) -> str:
    body = _body(args, "add", "remove")
    return _dump(await _json(await api("POST", f"/api/v1/pages/{args['page_id']}/tags", body)))


async def _add_row(api: Api, args: dict[str, Any]) -> str:
    body = _body(args, "title", "values")
    path = f"/api/v1/databases/{args['database_id']}/rows"
    return _dump(await _json(await api("POST", path, body)))


async def instructions(api: Api) -> str:
    """The general instructions, then the guidelines of the workspaces the token reaches,
    as far as `MAX_GUIDELINES` (#499)."""
    try:
        spaces = await _json(await api("GET", "/api/v1/workspaces", None))
    except ToolFailed:
        return GENERAL
    parts: list[str] = []
    left = MAX_GUIDELINES
    cut: list[str] = []
    for space in spaces:
        try:
            text = await _guidelines_text(api, str(space["id"]))
        except ToolFailed:
            continue
        if not text or not text.strip():
            continue
        block = f"## Guidelines of the workspace “{space.get('name')}” ({space['id']})\n\n"
        block += text.strip()
        if len(block) > left:
            cut.append(str(space["id"]))
            continue
        parts.append(block)
        left -= len(block)
    if cut:
        parts.append(
            "Guidelines of other workspaces are not shown here: read them with "
            f"get_guidelines ({', '.join(cut)})."
        )
    return "\n\n".join([GENERAL, *parts])


async def _set_properties(api: Api, args: dict[str, Any]) -> str:
    page = args["page_id"]
    body = {"values": args["values"]}
    return _dump(await _json(await api("PATCH", f"/api/v1/pages/{page}/properties", body)))


TOOLS = (
    Tool(
        "list_workspaces",
        "List workspaces",
        "The workspaces this token reaches, with your role in each.",
        {},
        (),
        False,
        _workspaces,
    ),
    Tool(
        "list_pages",
        "List the pages of a workspace",
        "The tree of a workspace: pages, folders and databases, with their parent and tags.",
        {"workspace_id": _id("The workspace.")},
        ("workspace_id",),
        False,
        _tree,
    ),
    Tool(
        "search",
        "Search pages",
        "Searches the pages of a workspace by words, or by meaning (`by_meaning`), "
        "and returns the matching pages with an excerpt.",
        {
            "workspace_id": _id("The workspace."),
            "query": {"type": "string", "minLength": 1},
            "by_meaning": {"type": "boolean", "default": False},
            "limit": {"type": "integer", "minimum": 1, "maximum": 20},
        },
        ("workspace_id", "query"),
        False,
        _search,
    ),
    Tool(
        "read_page",
        "Read a page",
        "The content of a page, in Markdown.",
        {"page_id": _id("The page.")},
        ("page_id",),
        False,
        _read_page,
    ),
    Tool(
        "read_database",
        "Read a database",
        "The rows of a database, as CSV with a header line.",
        {"database_id": _id("The database.")},
        ("database_id",),
        False,
        _read_database,
    ),
    Tool(
        "create_page",
        "Create a page",
        "Creates a page from Markdown, at the root or under a folder or page, optionally "
        "from a template, with property values. [[Title]] links to the page of that title."
        + FOLLOW,
        {
            "workspace_id": _id("The workspace."),
            "title": {"type": "string"},
            "parent_id": _id("A folder or page; none: the root."),
            "template_id": _id("A template of the workspace."),
            "markdown": {"type": "string"},
            "properties": {"type": "object", "description": "Values by property name."},
        },
        ("workspace_id", "title"),
        True,
        _create_page,
    ),
    Tool(
        "edit_page",
        "Write in a page",
        "Adds Markdown at the end of a page (`append`), or replaces its content (`replace`). "
        "With `heading`, only within the section under that heading: `append` adds at its "
        "end, `replace` replaces its content and keeps the heading." + FOLLOW,
        {
            "page_id": _id("The page."),
            "markdown": {"type": "string", "minLength": 1},
            "mode": {"type": "string", "enum": ["append", "replace"], "default": "append"},
            "heading": {
                "type": "string",
                "minLength": 1,
                "description": "The text of a heading of the page (case ignored).",
            },
        },
        ("page_id", "markdown"),
        True,
        _edit_page,
    ),
    Tool(
        "set_properties",
        "Set properties",
        "Sets property values of a page or a database row, by property name; null empties."
        + FOLLOW,
        {"page_id": _id("The page or row."), "values": {"type": "object"}},
        ("page_id", "values"),
        True,
        _set_properties,
    ),
    Tool(
        "get_guidelines",
        "Read the AI guidelines",
        "How a workspace is organised, written by its owners for AI: where to file pages, "
        "their format, the templates and properties to use. Read it before writing.",
        {"workspace_id": _id("The workspace.")},
        ("workspace_id",),
        False,
        _get_guidelines,
    ),
    Tool(
        "list_templates",
        "List templates",
        "The page templates and database row templates of a workspace: pass their id to "
        "create_page (`template_id`). `default_for` names the folders, pages or databases "
        "whose new items start from it.",
        {"workspace_id": _id("The workspace.")},
        ("workspace_id",),
        False,
        _templates,
    ),
    Tool(
        "move_page",
        "Move a page",
        "Files a page, folder or database last under a folder or page; without `parent_id`, "
        "at the root of its workspace." + FOLLOW,
        {"page_id": _id("The page to move."), "parent_id": _id("A folder or page.")},
        ("page_id",),
        True,
        _move_page,
    ),
    Tool(
        "set_tags",
        "Set tags",
        "Adds tags to a page by name (a new name creates the tag) and removes others." + FOLLOW,
        {
            "page_id": _id("The page."),
            "add": {"type": "array", "items": {"type": "string"}, "maxItems": 50},
            "remove": {"type": "array", "items": {"type": "string"}, "maxItems": 50},
        },
        ("page_id",),
        True,
        _set_tags,
    ),
    Tool(
        "add_row",
        "Add a database row",
        "Adds a row at the end of a database, with a title and values by column name "
        "(select: an option name; null empties)." + FOLLOW,
        {
            "database_id": _id("The database."),
            "title": {"type": "string"},
            "values": {"type": "object", "description": "Values by column name."},
        },
        ("database_id",),
        True,
        _add_row,
    ),
)
_BY_NAME = {tool.name: tool for tool in TOOLS}


class BadArguments(Exception):
    """Arguments outside the tool's schema: refused before any call of the API."""


def _value(name: str, prop: dict[str, Any], value: Any) -> Any:
    """The value checked against its property's schema; an id in its canonical form, so
    that it can only name a resource, never another path of the API."""
    if "enum" in prop and value not in prop["enum"]:
        raise BadArguments(f"{name}: one of {', '.join(map(str, prop['enum']))}")
    match prop.get("type"):
        case "string":
            if not isinstance(value, str):
                raise BadArguments(f"{name}: a string")
            if len(value) < prop.get("minLength", 0):
                raise BadArguments(f"{name}: may not be empty")
            if prop.get("format") == "uuid":
                try:
                    return str(uuid.UUID(value))
                except ValueError:
                    raise BadArguments(f"{name}: an id (UUID)") from None
        case "boolean":
            if not isinstance(value, bool):
                raise BadArguments(f"{name}: true or false")
        case "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                raise BadArguments(f"{name}: an integer")
            if not prop.get("minimum", value) <= value <= prop.get("maximum", value):
                raise BadArguments(f"{name}: from {prop['minimum']} to {prop['maximum']}")
        case "object":
            if not isinstance(value, dict):
                raise BadArguments(f"{name}: an object")
        case "array":
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise BadArguments(f"{name}: a list of strings")
            if len(value) > prop.get("maxItems", len(value)):
                raise BadArguments(f"{name}: at most {prop['maxItems']} items")
        case other:
            raise AssertionError(other)
    return value


def checked_arguments(tool: Tool, arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments of a call, each one named and allowed by the tool's schema (#538)."""
    unknown = sorted(name for name in arguments if name not in tool.properties)
    if unknown:
        raise BadArguments(f"Unknown arguments: {', '.join(unknown)}")
    missing = [name for name in tool.required if name not in arguments]
    if missing:
        raise BadArguments(f"Missing arguments: {', '.join(missing)}")
    return {name: _value(name, tool.properties[name], value) for name, value in arguments.items()}


def _result(message_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "result": result}


def _error(message_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": message}}


def _unauthorized(detail: str) -> JSONResponse:
    return JSONResponse(
        {"detail": detail, "code": "token_invalid", "params": {}},
        status_code=status.HTTP_401_UNAUTHORIZED,
        headers={"WWW-Authenticate": 'Bearer realm="trameo"'},
    )


async def _handle(
    message: dict[str, Any], tools: tuple[Tool, ...], api: Api
) -> dict[str, Any] | None:
    """One JSON-RPC message: its answer, or None for a notification."""
    method = message.get("method")
    message_id = message.get("id")
    if not isinstance(method, str):
        return _error(message_id, -32600, "Invalid request")
    if "id" not in message:  # a notification: nothing to answer
        return None
    params = message.get("params") or {}
    match method:
        case "initialize":
            asked = params.get("protocolVersion")
            return _result(
                message_id,
                {
                    "protocolVersion": asked if asked in VERSIONS else VERSIONS[-1],
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "trameo", "title": "Trameo", "version": __version__},
                    "instructions": await instructions(api),
                },
            )
        case "ping":
            return _result(message_id, {})
        case "tools/list":
            return _result(message_id, {"tools": [tool.describe() for tool in tools]})
        case "tools/call":
            tool = next((t for t in tools if t.name == params.get("name")), None)
            if tool is None:
                return _error(message_id, -32602, f"Unknown tool: {params.get('name')}")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return _error(message_id, -32602, "Arguments must be an object")
            try:
                checked = checked_arguments(tool, arguments)
            except BadArguments as exc:
                return _error(message_id, -32602, str(exc))
            try:
                text = await tool.call(api, checked)
            except ToolFailed as exc:
                return _result(
                    message_id, {"content": [{"type": "text", "text": str(exc)}], "isError": True}
                )
            return _result(message_id, {"content": [{"type": "text", "text": text}]})
        case _:
            return _error(message_id, -32601, f"Unknown method: {method}")


@router.get("/api/mcp", include_in_schema=False)
async def no_stream() -> Response:
    """No stream opened by the server: the transport's GET is not offered."""
    return Response(status_code=status.HTTP_405_METHOD_NOT_ALLOWED, headers={"Allow": "POST"})


@router.post("/api/mcp", include_in_schema=False)
async def mcp(request: Request) -> Response:
    token = bearer_token(request)
    if not token:
        return _unauthorized("A personal access token is required")
    services = services_of(request)
    host = request.client.host if request.client else None
    user = await services.tokens.resolve(token, host)
    if user is None or user.token is None:
        return _unauthorized("Invalid, expired or revoked token")
    tools = tuple(t for t in TOOLS if not (t.writes and user.token.read_only))

    raw = await request.body()
    if len(raw) > MAX_BODY:
        return JSONResponse(_error(None, -32600, "Message too large"), status_code=413)
    try:
        message = json.loads(raw)
    except ValueError:
        return JSONResponse(_error(None, -32700, "Parse error"), status_code=400)
    if not isinstance(message, dict):
        return JSONResponse(_error(None, -32600, "One message per request"), status_code=400)

    headers = {"Authorization": f"Bearer {token}"}
    transport = httpx.ASGITransport(app=request.app, client=(host or "127.0.0.1", 0))
    async with httpx.AsyncClient(transport=transport, base_url="http://trameo") as client:

        async def api(
            method: str, path: str, body: Any = None, params: dict[str, Any] | None = None
        ) -> httpx.Response:
            return await client.request(method, path, headers=headers, json=body, params=params)

        answer = await _handle(message, tools, api)
    if answer is None:
        return Response(status_code=status.HTTP_202_ACCEPTED)
    return JSONResponse(answer)
