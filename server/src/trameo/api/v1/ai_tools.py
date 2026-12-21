"""MCP servers of the assistant (#217): declared by the administrator for the instance,
chosen by the owners of each workspace."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, status
from pydantic import BaseModel, Field

from trameo.ai import AiUnavailable, InvalidUrl, McpServerInfo, Unreadable, check_url
from trameo.ai.mcp_client import McpError, McpSession, RemoteTool
from trameo.api.ai_tools import takes_free_text
from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentAdmin, CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.core.network import AddressPolicy, BlockedAddress, client_for

router = APIRouter(tags=["ai"])

_HEADER = r"^[A-Za-z0-9-]{1,100}$"


class McpToolOut(BaseModel):
    name: str
    title: str
    description: str
    read_only: bool
    # Whether each call waits for the person's confirmation: changes, or reads with free
    # text in its arguments (#473).
    confirm: bool

    @classmethod
    def of(cls, tool: RemoteTool) -> McpToolOut:
        return cls(
            name=tool.name,
            title=tool.title,
            description=tool.description[:500],
            read_only=tool.read_only,
            confirm=not tool.read_only or takes_free_text(tool.schema),
        )


class McpServerOut(BaseModel):
    id: UUID
    name: str
    url: str
    header: str
    hint: str
    has_secret: bool

    @classmethod
    def of(cls, server: McpServerInfo) -> McpServerOut:
        return cls(
            id=server.id,
            name=server.name,
            url=server.url,
            header=server.header,
            hint=server.hint,
            has_secret=server.has_secret,
        )


class McpServerIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1, max_length=500)
    header: str = Field(default="Authorization", pattern=_HEADER)
    secret: str | None = Field(default=None, max_length=4000)


class McpServerChange(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    url: str | None = Field(default=None, min_length=1, max_length=500)
    header: str | None = Field(default=None, pattern=_HEADER)
    secret: str | None = Field(default=None, max_length=4000)
    clear_secret: bool = False


class McpServerTestedOut(BaseModel):
    server: McpServerOut
    tools: list[McpToolOut]


class WorkspaceMcpOut(BaseModel):
    id: UUID
    name: str
    enabled: bool


class WorkspaceMcpIn(BaseModel):
    servers: list[UUID] = Field(max_length=50)


def _url(url: str) -> str:
    try:
        return check_url(url)
    except InvalidUrl as exc:
        raise ApiError(422, "ai_bad_url", "Invalid URL") from exc


async def _tools(services: Services, url: str, headers: dict[str, str]) -> list[RemoteTool]:
    """Connects to a server and lists its tools: proves the URL and the header work."""
    try:
        async with client_for(AddressPolicy(open=True), services.ai.transport) as client:
            session = McpSession(client, url, headers)
            await session.start()
            return await session.tools()
    except McpError as exc:
        raise ApiError(
            422, "ai_mcp_failed", "The MCP server could not be used", {"reason": exc.reason}
        ) from exc
    except BlockedAddress as exc:
        raise ApiError(
            422, "ai_mcp_failed", "The MCP server could not be used", {"reason": "blocked"}
        ) from exc


@router.get("/admin/ai/mcp-servers", operation_id="listAiMcpServers")
async def list_servers(services: ServicesDep, admin: CurrentAdmin) -> list[McpServerOut]:
    del admin
    return [McpServerOut.of(s) for s in await services.ai.mcp_servers()]


@router.post(
    "/admin/ai/mcp-servers",
    operation_id="addAiMcpServer",
    status_code=status.HTTP_201_CREATED,
    responses={422: {"description": "invalid URL, or the server could not be used"}},
)
async def add_server(
    body: McpServerIn, services: ServicesDep, admin: CurrentAdmin
) -> McpServerTestedOut:
    """Declares an MCP server, after connecting to it and listing its tools."""
    del admin
    url = _url(body.url)
    secret = (body.secret or "").strip() or None
    tools = await _tools(services, url, {body.header: secret} if secret else {})
    try:
        server = await services.ai.add_mcp_server(
            name=body.name, url=url, header=body.header, secret=secret
        )
    except AiUnavailable as exc:
        raise ApiError(409, "ai_no_master_key", "AI is not set up on the server") from exc
    return McpServerTestedOut(
        server=McpServerOut.of(server), tools=[McpToolOut.of(t) for t in tools]
    )


@router.get(
    "/admin/ai/mcp-servers/{server_id}/tools",
    operation_id="listAiMcpServerTools",
    responses={404: {"description": "unknown server"}, 422: {"description": "unreachable"}},
)
async def server_tools(
    server_id: UUID, services: ServicesDep, admin: CurrentAdmin
) -> list[McpToolOut]:
    del admin
    server = next((s for s in await services.ai.mcp_servers() if s.id == server_id), None)
    if server is None:
        raise ApiError(404, "ai_mcp_not_found", "Unknown MCP server")
    try:
        headers = await services.ai.mcp_headers(server_id)
    except Unreadable as exc:
        raise ApiError(409, "ai_key_unreadable", "The header cannot be read") from exc
    return [McpToolOut.of(t) for t in await _tools(services, server.url, headers)]


@router.patch(
    "/admin/ai/mcp-servers/{server_id}",
    operation_id="updateAiMcpServer",
    responses={404: {"description": "unknown server"}},
)
async def update_server(
    server_id: UUID, body: McpServerChange, services: ServicesDep, admin: CurrentAdmin
) -> McpServerOut:
    del admin
    try:
        server = await services.ai.update_mcp_server(
            server_id,
            name=body.name,
            url=_url(body.url) if body.url is not None else None,
            header=body.header,
            secret=(body.secret or "").strip() or None,
            clear_secret=body.clear_secret,
        )
    except AiUnavailable as exc:
        raise ApiError(409, "ai_no_master_key", "AI is not set up on the server") from exc
    if server is None:
        raise ApiError(404, "ai_mcp_not_found", "Unknown MCP server")
    return McpServerOut.of(server)


@router.delete(
    "/admin/ai/mcp-servers/{server_id}",
    operation_id="deleteAiMcpServer",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_server(server_id: UUID, services: ServicesDep, admin: CurrentAdmin) -> None:
    del admin
    if not await services.ai.delete_mcp_server(server_id):
        raise ApiError(404, "ai_mcp_not_found", "Unknown MCP server")


async def _choices(services: Services, workspace_id: UUID) -> list[WorkspaceMcpOut]:
    enabled = set(await services.ai.workspace_mcp(workspace_id))
    return [
        WorkspaceMcpOut(id=s.id, name=s.name, enabled=s.id in enabled)
        for s in await services.ai.mcp_servers()
    ]


@router.get("/ai/workspaces/{workspace_id}/mcp-servers", operation_id="getAiWorkspaceMcp")
async def workspace_servers(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> list[WorkspaceMcpOut]:
    """The MCP servers of the instance, and whether the assistant may use them here."""
    await require(services, user, workspace_id, "read")
    return await _choices(services, workspace_id)


@router.put("/ai/workspaces/{workspace_id}/mcp-servers", operation_id="saveAiWorkspaceMcp")
async def save_workspace_servers(
    workspace_id: UUID, body: WorkspaceMcpIn, services: ServicesDep, user: CurrentUser
) -> list[WorkspaceMcpOut]:
    """Chooses the MCP servers the assistant may use in a workspace (owners)."""
    await require(services, user, workspace_id, "manage")
    known = {s.id for s in await services.ai.mcp_servers()}
    chosen = [s for s in dict.fromkeys(body.servers) if s in known]
    await services.ai.set_workspace_mcp(workspace_id, chosen, user.user.id)
    return await _choices(services, workspace_id)
