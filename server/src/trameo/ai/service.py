"""Keys, settings, chat history and usage of AI (ADR 0032).

This module knows nothing of workspaces, roles or pages: the API layer gives it the role
of the person and the content to send.
"""

import uuid
from collections.abc import AsyncIterator, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Literal, get_args
from uuid import UUID

import httpx
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from trameo.ai.models import (
    AiConversation,
    AiKey,
    AiMcpServer,
    AiMessage,
    AiSettingsRow,
    AiUsage,
    AiWorkspaceSettings,
)
from trameo.ai.prices import Price, cost_of, find_price
from trameo.ai.providers import (
    PRESETS,
    Embedded,
    Endpoint,
    GeneratedImage,
    Message,
    ModelInfo,
    Provider,
    Purpose,
    Shape,
    StreamEvent,
    ToolSpec,
    embed,
    generate_image,
    list_models,
    stream_chat,
)
from trameo.ai.settings import AiSettings, Feature, Level
from trameo.core.crypto import KeyBox, Sealed, Unreadable, hint
from trameo.core.network import AddressPolicy, client_for

Period = Literal["day", "week", "month"]
PERIODS: Final[tuple[Period, ...]] = get_args(Period)

SETTINGS_ROW = 1
MAX_LABEL = 100
TITLE_LENGTH = 80
# Sensible ceilings for the figures a request may record (#690): far above any real
# request, so a provider cannot distort usage or cost with absurd counts.
MAX_RECORDED_TOKENS = 100_000_000
MAX_RECORDED_IMAGES = 10_000


@dataclass(frozen=True, slots=True)
class Quota:
    """What each person may use with a key per period: tokens, money (#76), or both; the
    first one reached blocks."""

    tokens: int | None
    period: Period
    amount: Decimal | None = None


def period_bounds(period: Period, now: datetime) -> tuple[datetime, datetime]:
    """The calendar period holding `now`, in UTC: a day, a week from Monday, a month."""
    day = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "day":
        return day, day + timedelta(days=1)
    if period == "week":
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=7)
    start = day.replace(day=1)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start, end


@dataclass(frozen=True, slots=True)
class QuotaState:
    """Where a person stands with the quota of a key: tokens used, money spent (requests
    of unknown cost count in tokens only)."""

    tokens: int | None
    period: Period
    used: int
    resets_at: datetime
    amount: Decimal | None = None
    spent: Decimal = Decimal(0)

    @property
    def left(self) -> int | None:
        return None if self.tokens is None else max(0, self.tokens - self.used)

    @property
    def amount_left(self) -> Decimal | None:
        return None if self.amount is None else max(Decimal(0), self.amount - self.spent)

    @property
    def exhausted(self) -> bool:
        return (self.tokens is not None and self.used >= self.tokens) or (
            self.amount is not None and self.spent >= self.amount
        )


@dataclass(frozen=True, slots=True)
class McpServerInfo:
    id: UUID
    name: str
    url: str
    header: str
    # The end of the header's value, to recognize it.
    hint: str
    has_secret: bool


def priced(prices: Iterable[Price], provider: str, model: str, feature: Feature) -> bool:
    """Whether the cost of a request to `model` for `feature` can be known: images need a
    price per image, text a price for input and output tokens."""
    price = find_price(prices, provider, model)
    if price is None:
        return False
    if feature == "image":
        return price.image is not None
    return price.input is not None and price.output is not None


@dataclass(frozen=True, slots=True)
class KeyInfo:
    """A key as shown: never its secret."""

    id: UUID
    level: Level
    workspace_id: UUID | None
    owner_id: UUID | None
    provider: Provider
    label: str
    base_url: str | None
    hint: str
    has_secret: bool
    readable: bool
    roles: tuple[str, ...]
    models: tuple[ModelInfo, ...]
    default_model: str | None
    created_at: datetime
    quota: Quota | None = None

    @property
    def custom_url(self) -> bool:
        return self.base_url is not None

    @property
    def money_only(self) -> bool:
        """A quota in money and none in tokens: a request of unknown cost would not count
        (#672)."""
        return (
            self.quota is not None and self.quota.amount is not None and self.quota.tokens is None
        )

    def models_for(self, settings: AiSettings, feature: Feature) -> list[ModelInfo]:
        """The allowed models of this key that can do a feature: images need a model that
        generates them, text features one that chats. Under a quota in money only, the
        models whose price is known for that feature (#672)."""
        return [
            m
            for m in self.models
            if (m.image if feature == "image" else m.chat)
            and settings.model_allowed(self.provider, m.id)
            and (not self.money_only or priced(settings.price_list, self.provider, m.id, feature))
        ]

    def pick_model(
        self, settings: AiSettings, wanted: str | None = None, feature: Feature = "chat"
    ) -> ModelInfo | None:
        """The model for a feature: the one asked for, else the instance default of the
        feature if this key has it (writing and editing fall back on the chat's), else the key's
        default, else its first."""
        models = self.models_for(settings, feature)
        by_id = {m.id: m for m in models}
        if wanted is not None:
            return by_id.get(wanted)
        preferred = settings.default_models.get(feature) or (
            "" if feature == "image" else settings.default_models.get("chat", "")
        )
        provider, _, model = preferred.partition(":")
        if provider == self.provider and model in by_id:
            return by_id[model]
        if self.default_model in by_id:
            return by_id[self.default_model]
        return models[0] if models else None


@dataclass(frozen=True, slots=True)
class ConversationInfo:
    id: UUID
    workspace_id: UUID
    page_id: UUID | None
    title: str
    created_at: datetime
    updated_at: datetime
    local_only: bool = False


@dataclass(frozen=True, slots=True)
class MessageInfo:
    id: int
    role: str
    content: str
    pages: tuple[UUID, ...]
    model: str | None
    error: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class UsageLine:
    user_id: UUID | None
    requests: int
    input_tokens: int
    output_tokens: int
    images: int = 0
    # Indexing for semantic search (ADR 0033): requests of no person.
    indexing: bool = False
    # What the priced requests cost (#76), and how many had no price.
    cost: Decimal = Decimal(0)
    unpriced: int = 0


class AiUnavailable(Exception):
    """No master key: keys can be neither stored nor read."""


def _context(row: AiKey) -> str:
    """Associated data of a key's ciphertext: its identity."""
    return f"{row.id}|{row.level}|{row.workspace_id or ''}|{row.owner_id or ''}"


class AiService:
    def __init__(
        self,
        engine: AsyncEngine,
        box: KeyBox | None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._engine = engine
        self._box = box
        # Replaces the network in tests.
        self.transport = transport

    @property
    def available(self) -> bool:
        return self._box is not None

    # --- Settings -------------------------------------------------------------------------

    async def settings(self) -> AiSettings:
        async with self._engine.connect() as conn:
            raw = await conn.scalar(
                select(AiSettingsRow.value).where(AiSettingsRow.id == SETTINGS_ROW)
            )
        return AiSettings.of(raw)

    async def save_settings(self, settings: AiSettings) -> None:
        value = settings.as_json()
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(AiSettingsRow)
                .values(id=SETTINGS_ROW, value=value)
                .on_conflict_do_update(
                    index_elements=[AiSettingsRow.id],
                    set_={"value": value, "updated_at": func.now()},
                )
            )

    async def workspace_disabled(self, workspace_id: UUID) -> bool:
        async with self._engine.connect() as conn:
            found = await conn.scalar(
                select(AiWorkspaceSettings.disabled).where(
                    AiWorkspaceSettings.workspace_id == workspace_id
                )
            )
        return bool(found)

    async def disabled_workspaces(self) -> set[UUID]:
        """Workspaces whose owner turned AI off."""
        async with self._engine.connect() as conn:
            found = await conn.scalars(
                select(AiWorkspaceSettings.workspace_id).where(AiWorkspaceSettings.disabled)
            )
        return set(found)

    async def set_workspace_disabled(self, workspace_id: UUID, disabled: bool, by: UUID) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(AiWorkspaceSettings)
                .values(workspace_id=workspace_id, disabled=disabled, updated_by=by)
                .on_conflict_do_update(
                    index_elements=[AiWorkspaceSettings.workspace_id],
                    set_={"disabled": disabled, "updated_by": by, "updated_at": func.now()},
                )
            )

    async def guidelines_pages(self, workspace_ids: Collection[UUID]) -> dict[UUID, UUID]:
        """The AI guidelines page of each workspace that has one (#499)."""
        if not workspace_ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(
                    AiWorkspaceSettings.workspace_id, AiWorkspaceSettings.guidelines_page_id
                ).where(
                    AiWorkspaceSettings.workspace_id.in_(list(workspace_ids)),
                    AiWorkspaceSettings.guidelines_page_id.is_not(None),
                )
            )
            return {row[0]: row[1] for row in rows if row[1] is not None}

    async def set_guidelines_page(self, workspace_id: UUID, page_id: UUID | None, by: UUID) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(AiWorkspaceSettings)
                .values(workspace_id=workspace_id, guidelines_page_id=page_id, updated_by=by)
                .on_conflict_do_update(
                    index_elements=[AiWorkspaceSettings.workspace_id],
                    set_={
                        "guidelines_page_id": page_id,
                        "updated_by": by,
                        "updated_at": func.now(),
                    },
                )
            )

    # --- MCP servers (#217) ----------------------------------------------------------------

    @staticmethod
    def _server(row: AiMcpServer) -> McpServerInfo:
        return McpServerInfo(
            row.id, row.name, row.url, row.header, row.hint, row.secret is not None
        )

    async def mcp_servers(self) -> list[McpServerInfo]:
        async with AsyncSession(self._engine) as session:
            rows = await session.scalars(select(AiMcpServer).order_by(AiMcpServer.name))
            return [self._server(row) for row in rows]

    async def add_mcp_server(
        self, *, name: str, url: str, header: str, secret: str | None
    ) -> McpServerInfo:
        if self._box is None:
            raise AiUnavailable
        row = AiMcpServer(
            id=uuid.uuid4(), name=name.strip()[:MAX_LABEL], url=url, header=header.strip()
        )
        self._seal_server(row, secret)
        async with AsyncSession(self._engine, expire_on_commit=False) as session:
            session.add(row)
            await session.commit()
        return self._server(row)

    def _seal_server(self, row: AiMcpServer, secret: str | None) -> None:
        if not secret:
            row.secret, row.master_id, row.hint = None, None, ""
            return
        if self._box is None:
            raise AiUnavailable
        sealed = self._box.seal(secret.strip(), f"mcp|{row.id}")
        row.secret, row.master_id, row.hint = sealed.data, sealed.master_id, hint(secret)

    async def update_mcp_server(
        self,
        server_id: UUID,
        *,
        name: str | None = None,
        url: str | None = None,
        header: str | None = None,
        secret: str | None = None,
        clear_secret: bool = False,
    ) -> McpServerInfo | None:
        async with AsyncSession(self._engine, expire_on_commit=False) as session:
            row = await session.get(AiMcpServer, server_id)
            if row is None:
                return None
            if name is not None:
                row.name = name.strip()[:MAX_LABEL] or row.name
            if url is not None:
                row.url = url
            if header is not None:
                row.header = header.strip() or row.header
            if secret or clear_secret:
                self._seal_server(row, secret)
            row.updated_at = datetime.now(UTC)
            await session.commit()
            return self._server(row)

    async def delete_mcp_server(self, server_id: UUID) -> bool:
        async with self._engine.begin() as conn:
            gone = await conn.execute(delete(AiMcpServer).where(AiMcpServer.id == server_id))
            await conn.execute(
                update(AiWorkspaceSettings)
                .where(AiWorkspaceSettings.mcp_servers.contains([server_id]))
                .values(mcp_servers=func.array_remove(AiWorkspaceSettings.mcp_servers, server_id))
            )
        return bool(gone.rowcount)

    async def mcp_headers(self, server_id: UUID) -> dict[str, str]:
        """The authentication header of a server, opened. Raises `Unreadable`."""
        async with AsyncSession(self._engine) as session:
            row = await session.get(AiMcpServer, server_id)
        if row is None or row.secret is None or row.master_id is None:
            return {}
        if self._box is None:
            raise Unreadable
        return {row.header: self._box.open(Sealed(row.master_id, row.secret), f"mcp|{row.id}")}

    async def workspace_mcp(self, workspace_id: UUID) -> list[UUID]:
        """The MCP servers a workspace lets the assistant use, among those that exist."""
        async with self._engine.connect() as conn:
            chosen = await conn.scalar(
                select(AiWorkspaceSettings.mcp_servers).where(
                    AiWorkspaceSettings.workspace_id == workspace_id
                )
            )
            known = set(await conn.scalars(select(AiMcpServer.id)))
        return [server for server in chosen or [] if server in known]

    async def set_workspace_mcp(self, workspace_id: UUID, servers: list[UUID], by: UUID) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(AiWorkspaceSettings)
                .values(workspace_id=workspace_id, mcp_servers=servers, updated_by=by)
                .on_conflict_do_update(
                    index_elements=[AiWorkspaceSettings.workspace_id],
                    set_={"mcp_servers": servers, "updated_by": by, "updated_at": func.now()},
                )
            )

    # --- Keys -----------------------------------------------------------------------------

    def _info(self, row: AiKey) -> KeyInfo:
        readable = row.secret is None or (
            self._box is not None and row.master_id is not None and self._box.knows(row.master_id)
        )
        models = tuple(
            m
            for m in (ModelInfo.of(raw, row.provider) for raw in row.models or [])  # type: ignore[arg-type]
            if m
        )
        return KeyInfo(
            id=row.id,
            level=row.level,  # type: ignore[arg-type]
            workspace_id=row.workspace_id,
            owner_id=row.owner_id,
            provider=row.provider,  # type: ignore[arg-type]
            label=row.label,
            base_url=row.base_url,
            hint=row.hint,
            has_secret=row.secret is not None,
            readable=readable,
            roles=tuple(row.roles or ()),
            models=models,
            default_model=row.default_model,
            created_at=row.created_at,
            quota=(
                Quota(row.quota_tokens or None, row.quota_period, row.quota_amount)
                if (row.quota_tokens or row.quota_amount is not None)
                and row.quota_period in PERIODS
                else None
            ),
        )

    async def _rows(self, *conditions: Any) -> list[AiKey]:
        async with AsyncSession(self._engine) as session:
            result = await session.scalars(
                select(AiKey).where(*conditions).order_by(AiKey.created_at, AiKey.id)
            )
            return list(result)

    async def get_key(self, key_id: UUID) -> KeyInfo | None:
        rows = await self._rows(AiKey.id == key_id)
        return self._info(rows[0]) if rows else None

    async def global_keys(self) -> list[KeyInfo]:
        return [self._info(r) for r in await self._rows(AiKey.level == "global")]

    async def workspace_keys(self, workspace_id: UUID) -> list[KeyInfo]:
        rows = await self._rows(AiKey.level == "workspace", AiKey.workspace_id == workspace_id)
        return [self._info(r) for r in rows]

    async def personal_keys(self, user_id: UUID) -> list[KeyInfo]:
        rows = await self._rows(AiKey.level == "personal", AiKey.owner_id == user_id)
        return [self._info(r) for r in rows]

    async def key_owners(self, levels: Sequence[Level]) -> set[UUID]:
        """Accounts that added a key of these levels."""
        async with self._engine.connect() as conn:
            found = await conn.scalars(
                select(AiKey.owner_id).where(AiKey.level.in_(levels)).distinct()
            )
        return {owner for owner in found if owner is not None}

    def _secret(self, row: AiKey) -> str | None:
        if row.secret is None:
            return None
        if self._box is None or row.master_id is None:
            raise Unreadable(row.master_id or "")
        return self._box.open(Sealed(row.master_id, row.secret), _context(row))

    def endpoint(
        self,
        key: KeyInfo,
        secret: str | None,
        client: httpx.AsyncClient,
    ) -> Endpoint:
        base = key.base_url or PRESETS[key.provider].base_url or ""
        return Endpoint(key.provider, base, secret, client)

    def policy(self, level: Level, base_url: str | None, settings: AiSettings) -> AddressPolicy:
        """Administrator URLs and the providers' own are called as is; custom URLs of owners
        and people may not reach the server's network (ADR 0032)."""
        if level == "global" or base_url is None:
            return AddressPolicy(open=True)
        return AddressPolicy.restricted(settings.allowed_networks)

    async def probe(
        self,
        provider: Provider,
        base_url: str | None,
        secret: str | None,
        level: Level,
        settings: AiSettings,
    ) -> list[ModelInfo]:
        """The models a key gives access to: proves the key and the URL work."""
        base = base_url or PRESETS[provider].base_url or ""
        async with client_for(self.policy(level, base_url, settings), self.transport) as client:
            return await list_models(Endpoint(provider, base, secret, client))

    async def add_key(
        self,
        *,
        level: Level,
        workspace_id: UUID | None,
        owner_id: UUID,
        provider: Provider,
        label: str,
        base_url: str | None,
        secret: str | None,
        roles: Sequence[str],
        models: Sequence[ModelInfo],
        default_model: str | None,
    ) -> KeyInfo:
        if self._box is None:
            raise AiUnavailable
        row = AiKey(
            id=uuid.uuid4(),
            level=level,
            workspace_id=workspace_id,
            owner_id=owner_id,
            provider=provider,
            label=label.strip()[:MAX_LABEL] or PRESETS[provider].label,
            base_url=base_url,
            roles=list(roles),
            models=[m.as_json() for m in models],
            default_model=default_model,
        )
        if secret:
            sealed = self._box.seal(secret.strip(), _context(row))
            row.secret, row.master_id, row.hint = sealed.data, sealed.master_id, hint(secret)
        async with AsyncSession(self._engine, expire_on_commit=False) as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
        return self._info(row)

    async def update_key(
        self,
        key_id: UUID,
        *,
        label: str | None = None,
        roles: Sequence[str] | None = None,
        default_model: str | None = None,
        clear_default: bool = False,
        secret: str | None = None,
        models: Sequence[ModelInfo] | None = None,
        quota: Quota | None = None,
        clear_quota: bool = False,
    ) -> KeyInfo | None:
        async with AsyncSession(self._engine, expire_on_commit=False) as session:
            row = await session.get(AiKey, key_id)
            if row is None:
                return None
            if label is not None:
                row.label = label.strip()[:MAX_LABEL] or row.label
            if roles is not None:
                row.roles = list(roles)
            if default_model is not None or clear_default:
                row.default_model = default_model
            if models is not None:
                row.models = [m.as_json() for m in models]
            if quota is not None or clear_quota:
                row.quota_tokens = quota.tokens if quota else None
                row.quota_amount = quota.amount if quota else None
                row.quota_period = quota.period if quota else None
            if secret:
                if self._box is None:
                    raise AiUnavailable
                sealed = self._box.seal(secret.strip(), _context(row))
                row.secret, row.master_id, row.hint = sealed.data, sealed.master_id, hint(secret)
            row.updated_at = datetime.now(UTC)
            await session.commit()
            await session.refresh(row)
            return self._info(row)

    async def delete_key(self, key_id: UUID) -> bool:
        async with self._engine.begin() as conn:
            result = await conn.execute(delete(AiKey).where(AiKey.id == key_id))
        return bool(result.rowcount)

    async def key_secret(self, key_id: UUID) -> str | None:
        rows = await self._rows(AiKey.id == key_id)
        if not rows:
            raise LookupError(key_id)
        return self._secret(rows[0])

    async def rotate(self) -> tuple[int, int]:
        """Encrypts every key again with the current master key: (re-encrypted, unreadable)."""
        if self._box is None:
            raise AiUnavailable
        done = failed = 0
        async with AsyncSession(self._engine) as session:
            rows = list(await session.scalars(select(AiKey).where(AiKey.secret.is_not(None))))
            for row in rows:
                if row.master_id == self._box.current_id:
                    continue
                try:
                    secret = self._secret(row)
                except Unreadable:
                    failed += 1
                    continue
                if secret is None:
                    continue
                sealed = self._box.seal(secret, _context(row))
                row.secret, row.master_id = sealed.data, sealed.master_id
                done += 1
            servers = await session.scalars(
                select(AiMcpServer).where(AiMcpServer.secret.is_not(None))
            )
            for server in servers:
                if (
                    server.master_id == self._box.current_id
                    or server.master_id is None
                    or server.secret is None
                ):
                    continue
                try:
                    opened = self._box.open(
                        Sealed(server.master_id, server.secret), f"mcp|{server.id}"
                    )
                except Unreadable:
                    failed += 1
                    continue
                sealed = self._box.seal(opened, f"mcp|{server.id}")
                server.secret, server.master_id = sealed.data, sealed.master_id
                done += 1
            await session.commit()
        return done, failed

    # --- Choosing a key -------------------------------------------------------------------

    def key_allowed(self, key: KeyInfo, settings: AiSettings) -> bool:
        """A custom endpoint whose right the administrator withdrew is not used."""
        if not key.readable or not key.custom_url:
            return key.readable
        if key.level == "workspace":
            return settings.owners_custom_urls
        if key.level == "personal":
            return settings.people_custom_urls
        return True

    async def usable_keys(
        self,
        user_id: UUID,
        workspace_id: UUID,
        role: str,
        settings: AiSettings,
        feature: Feature = "chat",
        *,
        workspace_authors: Collection[UUID],
    ) -> list[KeyInfo]:
        """The keys this person may use in this workspace for a feature, in the order of the
        levels set by the administrator. A workspace key is used only while the account that
        added it is among `workspace_authors`: the owners of the workspace (#122)."""
        found: dict[str, list[KeyInfo]] = {
            "personal": await self.personal_keys(user_id),
            "workspace": [
                k
                for k in await self.workspace_keys(workspace_id)
                if role in k.roles and k.owner_id in workspace_authors
            ],
            "global": [k for k in await self.global_keys() if role in k.roles],
        }
        ordered = [key for level in settings.order for key in found[level]]
        return [
            k for k in ordered if self.key_allowed(k, settings) and k.models_for(settings, feature)
        ]

    async def quota_states(
        self, user_id: UUID, keys: Sequence[KeyInfo], now: datetime | None = None
    ) -> dict[UUID, QuotaState]:
        """Where this person stands with the quota of each key that has one."""
        now = now or datetime.now(UTC)
        found: dict[UUID, QuotaState] = {}
        limited = [(k, k.quota) for k in keys if k.quota is not None]
        if not limited:
            return found
        async with self._engine.connect() as conn:
            for key, quota in limited:
                start, end = period_bounds(quota.period, now)
                row = (
                    await conn.execute(
                        select(
                            func.coalesce(
                                func.sum(AiUsage.input_tokens + AiUsage.output_tokens), 0
                            ),
                            func.coalesce(func.sum(AiUsage.cost), 0),
                        ).where(
                            AiUsage.user_id == user_id,
                            AiUsage.key_id == key.id,
                            AiUsage.created_at >= start,
                        )
                    )
                ).one()
                found[key.id] = QuotaState(
                    quota.tokens,
                    quota.period,
                    int(row[0] or 0),
                    end,
                    quota.amount,
                    Decimal(row[1] or 0),
                )
        return found

    # --- Chat -----------------------------------------------------------------------------

    async def stream(
        self,
        key: KeyInfo,
        model: str,
        system: str,
        messages: list[Message],
        settings: AiSettings,
        tools: Sequence[ToolSpec] = (),
        *,
        local: bool,
    ) -> AsyncIterator[StreamEvent]:
        secret = await self.key_secret(key.id)
        # A request that carries content limited to local models reaches only a local address,
        # checked when the connection is made (#682), among those this key may reach.
        policy = self.policy(key.level, key.base_url, settings)
        if local:
            policy = policy.local()
        async with client_for(policy, self.transport) as client:
            async for event in stream_chat(
                self.endpoint(key, secret, client), model, system, messages, tools
            ):
                yield event

    async def generate(
        self, key: KeyInfo, model: str, prompt: str, shape: Shape, settings: AiSettings
    ) -> GeneratedImage:
        secret = await self.key_secret(key.id)
        policy = self.policy(key.level, key.base_url, settings)
        async with client_for(policy, self.transport) as client:
            return await generate_image(self.endpoint(key, secret, client), model, prompt, shape)

    # --- Embeddings (ADR 0033) -------------------------------------------------------------

    async def embedding_key(self, settings: AiSettings) -> tuple[KeyInfo, ModelInfo] | None:
        """The global key and model chosen for semantic search, when it is on and usable."""
        if not self.available or not settings.enabled or settings.embedding is None:
            return None
        key_id, model_id = settings.embedding
        try:
            key = await self.get_key(UUID(key_id))
        except ValueError:
            return None
        if key is None or key.level != "global" or not self.key_allowed(key, settings):
            return None
        model = next((m for m in key.models if m.id == model_id and m.embedding), None)
        if model is None or not settings.model_allowed(key.provider, model.id):
            return None
        return key, model

    async def embed(
        self,
        key: KeyInfo,
        model: str,
        texts: list[str],
        settings: AiSettings,
        purpose: Purpose = "document",
        *,
        local: bool,
    ) -> Embedded:
        """`local`: the texts may only reach a local address, as for `stream`."""
        secret = await self.key_secret(key.id)
        policy = self.policy(key.level, key.base_url, settings)
        if local:
            policy = policy.local()
        async with client_for(policy, self.transport) as client:
            return await embed(self.endpoint(key, secret, client), model, texts, purpose)

    async def start_conversation(
        self,
        user_id: UUID,
        workspace_id: UUID,
        page_id: UUID | None,
        question: str,
        local_only: bool = False,
    ) -> ConversationInfo:
        title = " ".join(question.split())
        if len(title) > TITLE_LENGTH:
            title = title[: TITLE_LENGTH - 1] + "…"
        row = AiConversation(
            id=uuid.uuid4(),
            user_id=user_id,
            workspace_id=workspace_id,
            page_id=page_id,
            title=title,
            local_only=local_only,
        )
        async with AsyncSession(self._engine, expire_on_commit=False) as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
        return _conversation(row)

    async def conversation(self, user_id: UUID, conversation_id: UUID) -> ConversationInfo | None:
        """A conversation of this account; another's is never found."""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(AiConversation).where(
                        AiConversation.id == conversation_id, AiConversation.user_id == user_id
                    )
                )
            ).first()
        return _conversation(row) if row is not None else None

    async def conversations(self, user_id: UUID, workspace_id: UUID) -> list[ConversationInfo]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AiConversation)
                .where(
                    AiConversation.user_id == user_id, AiConversation.workspace_id == workspace_id
                )
                .order_by(AiConversation.updated_at.desc())
                .limit(200)
            )
            return [_conversation(r) for r in rows]

    async def messages(self, conversation_id: UUID) -> list[MessageInfo]:
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(AiMessage)
                .where(AiMessage.conversation_id == conversation_id)
                .order_by(AiMessage.id)
            )
            return [
                MessageInfo(
                    r.id, r.role, r.content, tuple(r.pages or ()), r.model, r.error, r.created_at
                )
                for r in rows
            ]

    async def keep_local(self, conversation_id: UUID) -> None:
        """From now on, only local models may continue the conversation."""
        async with self._engine.begin() as conn:
            await conn.execute(
                update(AiConversation)
                .where(AiConversation.id == conversation_id)
                .values(local_only=True)
            )

    async def add_message(
        self,
        conversation_id: UUID,
        role: str,
        content: str,
        *,
        pages: Sequence[UUID] = (),
        model: str | None = None,
        error: str | None = None,
    ) -> None:
        async with self._engine.begin() as conn:
            there = await conn.scalar(
                select(AiConversation.id)
                .where(AiConversation.id == conversation_id)
                .with_for_update()
            )
            if there is None:
                # Deleted during the answer.
                return
            await conn.execute(
                insert(AiMessage).values(
                    conversation_id=conversation_id,
                    role=role,
                    content=content,
                    pages=list(pages),
                    model=model,
                    error=error,
                )
            )
            await conn.execute(
                update(AiConversation)
                .where(AiConversation.id == conversation_id)
                .values(updated_at=func.now())
            )

    async def delete_conversation(self, user_id: UUID, conversation_id: UUID) -> bool:
        async with self._engine.begin() as conn:
            result = await conn.execute(
                delete(AiConversation).where(
                    AiConversation.id == conversation_id, AiConversation.user_id == user_id
                )
            )
        return bool(result.rowcount)

    async def purge(self, months: int, now: datetime | None = None) -> int:
        """Removes the messages older than the retention, then the empty conversations."""
        if months <= 0:
            return 0
        horizon = (now or datetime.now(UTC)) - timedelta(days=months * 30)
        async with self._engine.begin() as conn:
            result = await conn.execute(delete(AiMessage).where(AiMessage.created_at < horizon))
            empty = select(AiMessage.id).where(AiMessage.conversation_id == AiConversation.id)
            await conn.execute(
                delete(AiConversation).where(~empty.exists(), AiConversation.updated_at < horizon)
            )
        return result.rowcount or 0

    # --- Usage ----------------------------------------------------------------------------

    async def record_usage(
        self,
        *,
        user_id: UUID | None,
        workspace_id: UUID | None,
        key: KeyInfo,
        model: str,
        feature: str,
        input_tokens: int,
        output_tokens: int,
        estimated: bool,
        images: int = 0,
    ) -> None:
        """Records a request, with its cost at today's prices (#76)."""
        # A custom provider could send absurd figures: keep them within sensible limits so
        # they cannot distort usage or cost (#690).
        input_tokens = min(max(input_tokens, 0), MAX_RECORDED_TOKENS)
        output_tokens = min(max(output_tokens, 0), MAX_RECORDED_TOKENS)
        images = min(max(images, 0), MAX_RECORDED_IMAGES)
        settings = await self.settings()
        cost = cost_of(
            find_price(settings.price_list, key.provider, model),
            input_tokens,
            output_tokens,
            images,
        )
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(AiUsage).values(
                    user_id=user_id,
                    workspace_id=workspace_id,
                    # None when the key was deleted during the answer.
                    key_id=select(AiKey.id).where(AiKey.id == key.id).scalar_subquery(),
                    level=key.level,
                    provider=key.provider,
                    model=model,
                    feature=feature,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    images=images,
                    estimated=estimated,
                    cost=cost,
                )
            )

    async def reserve_usage(
        self,
        *,
        user_id: UUID | None,
        workspace_id: UUID | None,
        key: KeyInfo,
        model: str,
        feature: str,
        input_tokens: int,
    ) -> int:
        """Records a request while it is still running, so it counts toward the quota before
        it finishes (#737): its known input tokens at today's prices. `settle_usage` replaces
        it with the real cost once the request ends; `drop_usage` removes it if it produced
        nothing. Returns the row's id."""
        input_tokens = min(max(input_tokens, 0), MAX_RECORDED_TOKENS)
        settings = await self.settings()
        cost = cost_of(find_price(settings.price_list, key.provider, model), input_tokens, 0, 0)
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    insert(AiUsage)
                    .values(
                        user_id=user_id,
                        workspace_id=workspace_id,
                        key_id=select(AiKey.id).where(AiKey.id == key.id).scalar_subquery(),
                        level=key.level,
                        provider=key.provider,
                        model=model,
                        feature=feature,
                        input_tokens=input_tokens,
                        output_tokens=0,
                        images=0,
                        estimated=True,
                        cost=cost,
                    )
                    .returning(AiUsage.id)
                )
            ).one()
        return int(row.id)

    async def settle_usage(
        self,
        reservation: int,
        *,
        key: KeyInfo,
        model: str,
        input_tokens: int,
        output_tokens: int,
        estimated: bool,
        images: int = 0,
    ) -> None:
        """Replaces a reservation with the request's real cost once it finished (#737)."""
        input_tokens = min(max(input_tokens, 0), MAX_RECORDED_TOKENS)
        output_tokens = min(max(output_tokens, 0), MAX_RECORDED_TOKENS)
        images = min(max(images, 0), MAX_RECORDED_IMAGES)
        settings = await self.settings()
        cost = cost_of(
            find_price(settings.price_list, key.provider, model),
            input_tokens,
            output_tokens,
            images,
        )
        async with self._engine.begin() as conn:
            await conn.execute(
                update(AiUsage)
                .where(AiUsage.id == reservation)
                .values(
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    images=images,
                    estimated=estimated,
                    cost=cost,
                )
            )

    async def drop_usage(self, reservation: int) -> None:
        """Removes a reservation whose request produced nothing (#737)."""
        async with self._engine.begin() as conn:
            await conn.execute(delete(AiUsage).where(AiUsage.id == reservation))

    async def usage(
        self, *, key_ids: Sequence[UUID] | None = None, user_id: UUID | None = None, days: int = 30
    ) -> list[UsageLine]:
        """Tokens per person over the last `days`: of some keys, or of one person."""
        since = datetime.now(UTC) - timedelta(days=days)
        indexing = (AiUsage.user_id.is_(None) & (AiUsage.feature == "embed")).label("indexing")
        query = (
            select(
                AiUsage.user_id,
                func.count(),
                func.coalesce(func.sum(AiUsage.input_tokens), 0),
                func.coalesce(func.sum(AiUsage.output_tokens), 0),
                func.coalesce(func.sum(AiUsage.images), 0),
                indexing,
                func.sum(AiUsage.cost),
                func.count().filter(AiUsage.cost.is_(None)),
            )
            .where(AiUsage.created_at >= since)
            .group_by(AiUsage.user_id, indexing)
        )
        if key_ids is not None:
            if not key_ids:
                return []
            query = query.where(AiUsage.key_id.in_(key_ids))
        if user_id is not None:
            query = query.where(AiUsage.user_id == user_id)
        async with self._engine.connect() as conn:
            rows = await conn.execute(query)
            return [
                UsageLine(
                    r[0],
                    int(r[1]),
                    int(r[2]),
                    int(r[3]),
                    int(r[4]),
                    bool(r[5]),
                    Decimal(r[6]) if r[6] is not None else Decimal(0),
                    int(r[7]),
                )
                for r in rows
            ]


def _conversation(row: Any) -> ConversationInfo:
    return ConversationInfo(
        row.id,
        row.workspace_id,
        row.page_id,
        row.title,
        row.created_at,
        row.updated_at,
        row.local_only,
    )


__all__ = [
    "PERIODS",
    "AiService",
    "AiUnavailable",
    "ConversationInfo",
    "KeyInfo",
    "MessageInfo",
    "Period",
    "Quota",
    "QuotaState",
    "UsageLine",
    "period_bounds",
]
