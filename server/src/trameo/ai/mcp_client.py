"""A client of external MCP servers (#217): the assistant lists their tools and calls them.

Streamable HTTP transport: each JSON-RPC message is a POST; the server answers with JSON,
or with a stream of server-sent events that ends with the answer. A session id given at
initialization is sent back with each later message. The HTTP client comes from the
caller, made by `core.network.client_for` (the address guard)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from trameo.core.network import body_pieces

PROTOCOL = "2025-06-18"
MAX_MESSAGE = 4 * 1024 * 1024
MAX_TOOLS = 128
# Pages of `tools/list` read at most: a server may keep sending a next cursor (#538).
MAX_TOOL_PAGES = 16
# What a tool's answer may weigh in the conversation.
MAX_RESULT = 60_000


class McpError(Exception):
    """The server could not be reached, refused, or answered something unexpected."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(reason, detail)
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True, slots=True)
class RemoteTool:
    name: str
    title: str
    description: str
    schema: dict[str, Any]
    # Declared by the server as only reading; anything else asks for confirmation.
    read_only: bool


@dataclass(frozen=True, slots=True)
class ToolResult:
    text: str
    failed: bool


async def _read(response: httpx.Response) -> bytes:
    data = bytearray()
    async for chunk in body_pieces(response):
        data += chunk
        if len(data) > MAX_MESSAGE:
            raise McpError("too_large")
    return bytes(data)


def _events(raw: bytes) -> list[dict[str, Any]]:
    """The JSON-RPC messages of a stream of server-sent events."""
    found: list[dict[str, Any]] = []
    for block in raw.decode("utf-8", "replace").replace("\r\n", "\n").split("\n\n"):
        data = "\n".join(
            line[5:].lstrip() for line in block.split("\n") if line.startswith("data:")
        )
        if not data:
            continue
        try:
            message = json.loads(data)
        except ValueError:
            continue
        if isinstance(message, dict):
            found.append(message)
    return found


class McpSession:
    """One conversation with a server: `initialize`, then `tools/list` and `tools/call`."""

    def __init__(self, client: httpx.AsyncClient, url: str, headers: dict[str, str]) -> None:
        self._client = client
        self._url = url
        self._headers = {
            **headers,
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        self._next = 0
        self._version = PROTOCOL

    async def _post(self, message: dict[str, Any]) -> dict[str, Any] | None:
        try:
            async with self._client.stream(
                "POST", self._url, json=message, headers=self._headers
            ) as response:
                if response.status_code in (401, 403):
                    raise McpError("refused", str(response.status_code))
                if response.status_code == 202:
                    return None
                if response.status_code >= 400:
                    raise McpError("server_error", str(response.status_code))
                session = response.headers.get("mcp-session-id")
                if session:
                    self._headers["Mcp-Session-Id"] = session
                raw = await _read(response)
                kind = response.headers.get("content-type", "")
        except httpx.TimeoutException as exc:
            raise McpError("timeout") from exc
        except httpx.HTTPError as exc:
            raise McpError("unreachable") from exc
        if "id" not in message:
            return None
        if kind.startswith("text/event-stream"):
            answers = [m for m in _events(raw) if m.get("id") == message["id"]]
            if not answers:
                raise McpError("bad_answer")
            return answers[-1]
        try:
            answer = json.loads(raw)
        except ValueError as exc:
            raise McpError("bad_answer") from exc
        if not isinstance(answer, dict):
            raise McpError("bad_answer")
        return answer

    async def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._next += 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": self._next, "method": method}
        if params is not None:
            message["params"] = params
        answer = await self._post(message)
        if answer is None:
            raise McpError("bad_answer")
        if "error" in answer:
            error = answer["error"] if isinstance(answer["error"], dict) else {}
            raise McpError("tool_error", str(error.get("message") or ""))
        return answer.get("result")

    async def start(self) -> None:
        result = await self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "trameo", "title": "Trameo"},
            },
        )
        if isinstance(result, dict) and isinstance(result.get("protocolVersion"), str):
            self._version = result["protocolVersion"]
        self._headers["MCP-Protocol-Version"] = self._version
        await self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    async def tools(self) -> list[RemoteTool]:
        found: list[RemoteTool] = []
        cursor: str | None = None
        seen: set[str] = set()
        for _ in range(MAX_TOOL_PAGES):
            result = await self.request("tools/list", {"cursor": cursor} if cursor else {})
            if not isinstance(result, dict):
                raise McpError("bad_answer")
            for raw in result.get("tools") or []:
                if not isinstance(raw, dict) or not isinstance(raw.get("name"), str):
                    continue
                schema = raw.get("inputSchema")
                annotations = raw.get("annotations")
                notes: dict[str, Any] = annotations if isinstance(annotations, dict) else {}
                found.append(
                    RemoteTool(
                        raw["name"],
                        str(raw.get("title") or notes.get("title") or raw["name"]),
                        str(raw.get("description") or ""),
                        schema if isinstance(schema, dict) else {"type": "object"},
                        notes.get("readOnlyHint") is True,
                    )
                )
            following = result.get("nextCursor")
            cursor = following if isinstance(following, str) else None
            if cursor is None or cursor in seen or len(found) >= MAX_TOOLS:
                break
            seen.add(cursor)
        return found[:MAX_TOOLS]

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        try:
            result = await self.request("tools/call", {"name": name, "arguments": arguments})
        except McpError as exc:
            if exc.reason != "tool_error":
                raise
            return ToolResult(exc.detail or "The tool failed.", True)
        if not isinstance(result, dict):
            raise McpError("bad_answer")
        parts: list[str] = []
        for item in result.get("content") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "text" and isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif item.get("type") == "resource" and isinstance(item.get("resource"), dict):
                text = item["resource"].get("text")
                if isinstance(text, str):
                    parts.append(text)
            else:
                parts.append(f"[{item.get('type', 'content')}]")
        if not parts and "structuredContent" in result:
            parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
        text = "\n".join(parts)
        if len(text) > MAX_RESULT:
            text = text[:MAX_RESULT] + "\n[…]"
        return ToolResult(text, result.get("isError") is True)
