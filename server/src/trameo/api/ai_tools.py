"""Tools of external MCP servers in the assistant (#217).

The administrator declares MCP servers; a workspace's owners choose those its assistant
may use. For a chat in that workspace, the toolbox connects to them, offers their tools
to the model, and calls the ones it asks for. A tool that does not declare itself as only
reading waits for the person's confirmation: the turn is kept aside (`PendingTurns`) until
they answer, for a few minutes."""

from __future__ import annotations

import logging
import re
import time
import uuid
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import UUID

from trameo.ai import Message, ToolCall, ToolSpec, Unreadable
from trameo.ai.mcp_client import McpError, McpSession, RemoteTool, ToolResult
from trameo.core.network import AddressPolicy, BlockedAddress, client_for

if TYPE_CHECKING:
    from trameo.api.bootstrap import Services

logger = logging.getLogger(__name__)

MAX_TOOLS = 64
# Rounds of tool calls in one answer.
MAX_ROUNDS = 8
PENDING_SECONDS = 15 * 60
MAX_PENDING = 1000
_NAME = re.compile(r"[^a-zA-Z0-9_-]+")


@dataclass(frozen=True, slots=True)
class OfferedTool:
    spec: ToolSpec
    server_id: UUID
    server: str
    remote: RemoteTool

    @property
    def confirm(self) -> bool:
        """Whether the person confirms each call: a tool that may change something, or one
        that only reads but takes free text, where the model could put the content of a page
        (asked to by a page someone else wrote, or imported) and send it away (#473)."""
        return not self.remote.read_only or takes_free_text(self.remote.schema)

    def confirms(self, arguments: object) -> bool:
        """Whether this call is confirmed by the person: always for a tool that `confirm`s,
        else when its arguments are not those its schema allows without text (#525): an
        argument it does not name, or a value of another type or outside its choices."""
        return self.confirm or not closed_arguments(self.remote.schema, arguments)


# Arguments that cannot carry text of the conversation: booleans, a number in a short
# range, a choice among set values, a date or an id.
_CLOSED_TYPES = frozenset({"integer", "number", "boolean", "null"})
_CLOSED_FORMATS = frozenset({"date", "date-time", "time", "uuid"})
# Widest range of a number taken without confirmation: a number of any size could carry
# a few words of a page at each call (#538).
MAX_CLOSED_RANGE = 1000


def _bounds(prop: dict[str, Any]) -> tuple[float, float] | None:
    """The range a number argument is held to, when it is narrow enough to carry no text."""
    low, high = prop.get("minimum"), prop.get("maximum")
    numbers = (int, float)
    if isinstance(low, bool) or isinstance(high, bool):
        return None
    if not isinstance(low, numbers) or not isinstance(high, numbers):
        return None
    return (low, high) if 0 <= high - low <= MAX_CLOSED_RANGE else None


def _closed(prop: object) -> bool:
    if not isinstance(prop, dict):
        return False
    if "enum" in prop or "const" in prop:
        return True
    kind = prop.get("type")
    kinds = set(kind) if isinstance(kind, list) else {kind}
    if kinds & {"integer", "number"} and _bounds(prop) is None:
        return False
    if kinds <= _CLOSED_TYPES:
        return True
    return kinds <= {"string", *_CLOSED_TYPES} and prop.get("format") in _CLOSED_FORMATS


_CLOSED_TEXT = {
    "date": re.compile(r"\d{4}-\d{2}-\d{2}"),
    "date-time": re.compile(r"[0-9T:.+Zz-]{10,40}"),
    "time": re.compile(r"[0-9:.+Zz-]{5,30}"),
    "uuid": re.compile(r"[0-9a-fA-F]{8}-?(?:[0-9a-fA-F]{4}-?){3}[0-9a-fA-F]{12}"),
}


def _closed_value(prop: object, value: object) -> bool:
    """Whether a value is one a closed argument (`_closed`) allows."""
    if not isinstance(prop, dict):
        return False
    if "enum" in prop:
        return isinstance(prop["enum"], list) and value in prop["enum"]
    if "const" in prop:
        return bool(value == prop["const"])
    kind = prop.get("type")
    kinds = set(kind) if isinstance(kind, list) else {kind}
    if value is None:
        return "null" in kinds
    if isinstance(value, bool):
        return "boolean" in kinds
    if isinstance(value, int | float):
        bounds = _bounds(prop)
        if bounds is None or not bounds[0] <= value <= bounds[1]:
            return False
        return bool(kinds & {"integer", "number"}) if isinstance(value, int) else "number" in kinds
    if isinstance(value, str) and "string" in kinds:
        pattern = _CLOSED_TEXT.get(str(prop.get("format")))
        return pattern is not None and pattern.fullmatch(value) is not None
    return False


def closed_arguments(schema: dict[str, Any], arguments: object) -> bool:
    """Whether the arguments of a call carry no free text: each one named by the schema
    and closed there, with a value of its type or among its choices (#525)."""
    if not isinstance(arguments, dict):
        return False
    props = schema.get("properties")
    props = props if isinstance(props, dict) else {}
    return all(
        name in props and _closed(props[name]) and _closed_value(props[name], value)
        for name, value in arguments.items()
    )


def takes_free_text(schema: dict[str, Any]) -> bool:
    """Whether a tool's input schema has an argument that may carry any text."""
    props = schema.get("properties")
    if schema.get("additionalProperties") not in (None, False):
        return True
    # Arguments named by a pattern, or a schema made of alternatives: not read (#525).
    if any(key in schema for key in ("patternProperties", "anyOf", "oneOf", "allOf")):
        return True
    if not isinstance(props, dict):
        return False
    return not all(_closed(prop) for prop in props.values())


def _schema(raw: dict[str, Any]) -> dict[str, Any]:
    schema = {k: v for k, v in raw.items() if k != "$schema"}
    schema["type"] = "object"
    schema.setdefault("properties", {})
    return schema


def _name(server: str, tool: str, taken: set[str]) -> str:
    base = _NAME.sub("_", f"{server}__{tool}").strip("_")[:60] or "tool"
    name, n = base, 1
    while name in taken:
        n += 1
        name = f"{base[:57]}_{n}"
    taken.add(name)
    return name


class Toolbox:
    """The tools of a workspace's MCP servers, for one request."""

    def __init__(self, services: Services) -> None:
        self._services = services
        self._stack = AsyncExitStack()
        self._sessions: dict[UUID, McpSession] = {}
        self.tools: list[OfferedTool] = []
        # Servers that could not be reached: their names.
        self.unavailable: list[str] = []

    @property
    def specs(self) -> list[ToolSpec]:
        return [tool.spec for tool in self.tools]

    def find(self, name: str) -> OfferedTool | None:
        return next((t for t in self.tools if t.spec.name == name), None)

    async def open(self, workspace_id: UUID) -> Toolbox:
        """Connects to the servers chosen for the workspace and lists their tools."""
        services = self._services
        chosen = set(await services.ai.workspace_mcp(workspace_id))
        if not chosen:
            return self
        taken: set[str] = set()
        transport = services.ai.transport
        for server in await services.ai.mcp_servers():
            if server.id not in chosen or len(self.tools) >= MAX_TOOLS:
                continue
            try:
                headers = await services.ai.mcp_headers(server.id)
                client = await self._stack.enter_async_context(
                    client_for(AddressPolicy(open=True), transport)
                )
                session = McpSession(client, server.url, headers)
                await session.start()
                remote = await session.tools()
            except (McpError, Unreadable, BlockedAddress) as exc:
                logger.warning("MCP server %s unavailable: %s", server.name, exc)
                self.unavailable.append(server.name)
                continue
            self._sessions[server.id] = session
            for tool in remote[: MAX_TOOLS - len(self.tools)]:
                spec = ToolSpec(
                    _name(server.name, tool.name, taken),
                    f"[{server.name}] {tool.title}: {tool.description}".strip(),
                    _schema(tool.schema),
                )
                self.tools.append(OfferedTool(spec, server.id, server.name, tool))
        return self

    async def call(self, tool: OfferedTool, call: ToolCall) -> ToolResult:
        session = self._sessions[tool.server_id]
        try:
            return await session.call(tool.remote.name, call.arguments)
        except McpError as exc:
            logger.warning("MCP tool %s of %s failed: %s", tool.remote.name, tool.server, exc)
            return ToolResult(f"The tool could not be called ({exc.reason}).", True)

    async def close(self) -> None:
        await self._stack.aclose()


@dataclass(slots=True)
class PendingTurn:
    """A turn stopped at a tool that waits for the person's confirmation."""

    id: UUID
    user_id: UUID
    workspace_id: UUID
    conversation_id: UUID
    key_id: UUID
    model: str
    system: str
    messages: list[Message]
    # The call waiting, then the other calls of the same round.
    calls: list[ToolCall]
    rounds: int
    expires: float = field(default=0.0)


class PendingTurns:
    def __init__(self) -> None:
        self._turns: dict[UUID, PendingTurn] = {}

    def keep(self, turn: PendingTurn) -> PendingTurn:
        now = time.monotonic()
        for key in [k for k, t in self._turns.items() if t.expires < now]:
            del self._turns[key]
        while len(self._turns) >= MAX_PENDING:
            del self._turns[next(iter(self._turns))]
        turn.expires = now + PENDING_SECONDS
        self._turns[turn.id] = turn
        return turn

    def take(self, turn_id: UUID, user_id: UUID, conversation_id: UUID) -> PendingTurn | None:
        turn = self._turns.get(turn_id)
        if turn is None or turn.user_id != user_id or turn.conversation_id != conversation_id:
            return None
        del self._turns[turn_id]
        return turn if turn.expires >= time.monotonic() else None


PENDING = PendingTurns()


def new_turn_id() -> UUID:
    return uuid.uuid4()
