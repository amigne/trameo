"""AI providers and chatbot (ADR 0032).

- Keys at three levels: global (administrators), workspace (an owner; only they see it),
  personal (only its account). A key is never sent back: only its provider, label, models
  and last four characters.
- The chatbot reads the current page and its child pages itself, with the rights of the
  person, and streams the answer as server-sent events.
- Writing a page streams Markdown the same way, then sends it as Trameo blocks: the
  person's editor inserts them if they accept (ADR 0032, proposals). The server never
  writes the page.
"""

import json
import logging
import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import anyio
from fastapi import APIRouter, Query, status
from fastapi.responses import StreamingResponse
from pycrdt import XmlFragment
from pydantic import BaseModel, Field

from trameo.access import ROLES, Role, allows
from trameo.ai import (
    LEVELS,
    PRESETS,
    AiSettings,
    AiUnavailable,
    BlockedAddress,
    ContextPage,
    Delta,
    Feature,
    InvalidUrl,
    KeyInfo,
    Level,
    Message,
    ModelInfo,
    Provider,
    ProviderError,
    Unreadable,
    check_url,
    edit_prompt,
    fit_history,
    fit_pages,
    system_prompt,
    write_prompt,
)
from trameo.ai.providers import Usage, estimate_tokens
from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentAdmin, CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.blocks import Node, escape_markdown, expand_synced, fragment_to_json
from trameo.core.attributes import clean_aliases
from trameo.core.i18n import current_language, language_of, tr
from trameo.documents import CONTENT
from trameo.documents.models import Page
from trameo.documents.properties import root_entry
from trameo.identity import SessionUser
from trameo.transfer.markdown_in import Options as MarkdownOptions
from trameo.transfer.markdown_in import PageTarget
from trameo.transfer.markdown_in import convert as markdown_to_blocks
from trameo.workspaces import root_doc_id

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ai"])

DEFAULT_ROLES: tuple[Role, ...] = ("owner", "editor")
MAX_QUESTION = 20_000
MAX_CONTEXT_PAGES = 200


# --- Schemas ------------------------------------------------------------------------------


class ProviderOut(BaseModel):
    id: Provider
    label: str
    default_url: str | None
    key_required: bool
    url_required: bool


class MetaOut(BaseModel):
    available: bool = Field(description="False without a master key: keys cannot be stored.")
    enabled: bool = Field(description="False: an administrator turned AI off.")
    providers: list[ProviderOut]
    owners_custom_urls: bool
    people_custom_urls: bool


class ModelOut(BaseModel):
    id: str
    label: str
    context: int
    chat: bool


class KeyOut(BaseModel):
    id: UUID
    level: Level
    workspace_id: UUID | None
    provider: Provider
    label: str
    base_url: str | None
    hint: str = Field(description="Last four characters of the key, if long enough.")
    has_secret: bool
    readable: bool = Field(description="False: its master key is gone, enter it again.")
    usable: bool = Field(description="False: unreadable, or its custom URL is not allowed.")
    roles: list[Role]
    models: list[ModelOut]
    default_model: str | None
    created_at: datetime


class KeyIn(BaseModel):
    level: Level
    workspace_id: UUID | None = None
    provider: Provider
    label: str = Field(default="", max_length=100)
    base_url: str | None = Field(default=None, max_length=500)
    secret: str | None = Field(default=None, max_length=1000)
    roles: list[Role] | None = None
    model: str | None = Field(
        default=None,
        max_length=200,
        description="A model to use when a self-hosted server does not list its models.",
    )
    default_model: str | None = Field(default=None, max_length=200)


class KeyPatch(BaseModel):
    label: str | None = Field(default=None, max_length=100)
    secret: str | None = Field(default=None, max_length=1000)
    roles: list[Role] | None = None
    default_model: str | None = Field(default=None, max_length=200)


class UsageOut(BaseModel):
    user_id: UUID | None
    name: str | None
    requests: int
    input_tokens: int
    output_tokens: int


class SettingsOut(BaseModel):
    available: bool
    enabled: bool
    order: list[Level]
    owners_custom_urls: bool
    people_custom_urls: bool
    allowed_networks: list[str]
    allowed_models: dict[str, list[str]]
    default_models: dict[str, str]
    retention_months: int


class SettingsIn(BaseModel):
    enabled: bool
    order: list[Level] = Field(min_length=3, max_length=3)
    owners_custom_urls: bool
    people_custom_urls: bool
    allowed_networks: list[str] = Field(default_factory=list, max_length=50)
    allowed_models: dict[Provider, list[str]] = Field(default_factory=dict)
    default_models: dict[Feature, str] = Field(default_factory=dict)
    retention_months: int = Field(ge=0, le=1200)


class WorkspaceSettingsOut(BaseModel):
    disabled: bool


class WorkspaceSettingsIn(BaseModel):
    disabled: bool


class ChatKeyOut(BaseModel):
    id: UUID
    label: str
    provider: Provider
    level: Level
    models: list[ModelOut]
    model: str | None = Field(description="The model used unless another is chosen.")


class ContextPageOut(BaseModel):
    id: UUID
    title: str


class ChatStatusOut(BaseModel):
    available: bool
    reason: Literal["no_master_key", "instance_disabled", "workspace_disabled", "no_key"] | None = (
        None
    )
    keys: list[ChatKeyOut]
    pages: list[ContextPageOut] = Field(description="The pages a question would send.")


class ChatIn(BaseModel):
    workspace_id: UUID
    page_id: UUID | None = None
    conversation_id: UUID | None = None
    message: str = Field(min_length=1, max_length=MAX_QUESTION)
    key_id: UUID | None = None
    model: str | None = Field(default=None, max_length=200)


class WriteIn(BaseModel):
    workspace_id: UUID
    page_id: UUID = Field(description="The page to write, empty or new.")
    prompt: str = Field(min_length=1, max_length=MAX_QUESTION)
    key_id: UUID | None = None
    model: str | None = Field(default=None, max_length=200)
    context: bool = Field(
        default=True, description="Send the parent page and its other child pages."
    )


EditAction = Literal[
    "improve",
    "fix",
    "shorter",
    "longer",
    "formal",
    "casual",
    "translate_en",
    "translate_fr",
    "list",
    "table",
    "headings",
]

# The instructions of the actions, in English like every prompt.
EDIT_ACTIONS: dict[str, str] = {
    "improve": "Improve the writing: clearer and more fluent, same meaning and same length.",
    "fix": "Fix the spelling, grammar and punctuation only. Change nothing else.",
    "shorter": "Make it shorter, keeping the essential.",
    "longer": "Make it longer: develop the ideas, without inventing facts.",
    "formal": "Rewrite it in a more formal tone.",
    "casual": "Rewrite it in a more casual, friendly tone.",
    "translate_en": "Translate it into English.",
    "translate_fr": "Translate it into French.",
    "list": "Turn it into a list.",
    "table": "Turn it into a table.",
    "headings": "Structure it with headings, keeping all its content.",
}


class EditIn(BaseModel):
    workspace_id: UUID
    page_id: UUID = Field(description="The page of the text.")
    scope: Literal["selection", "page"]
    markdown: str = Field(min_length=1, max_length=200_000, description="The text to edit.")
    action: EditAction | None = None
    instruction: str | None = Field(default=None, max_length=MAX_QUESTION)
    key_id: UUID | None = None
    model: str | None = Field(default=None, max_length=200)


class WriteStatusOut(BaseModel):
    available: bool
    reason: (
        Literal["no_master_key", "instance_disabled", "workspace_disabled", "no_key", "read_only"]
        | None
    ) = None
    keys: list[ChatKeyOut]
    pages: list[ContextPageOut] = Field(description="The pages sent when context is on.")


class ConversationOut(BaseModel):
    id: UUID
    workspace_id: UUID
    page_id: UUID | None
    title: str
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    id: int
    role: Literal["user", "assistant"]
    content: str
    pages: list[UUID]
    model: str | None
    error: str | None
    created_at: datetime


class ConversationDetailOut(BaseModel):
    conversation: ConversationOut
    messages: list[MessageOut]


# --- Helpers ------------------------------------------------------------------------------


def _model_out(model: ModelInfo) -> ModelOut:
    return ModelOut(id=model.id, label=model.label, context=model.context, chat=model.chat)


def _key_out(services: Services, key: KeyInfo, settings: AiSettings) -> KeyOut:
    return KeyOut(
        id=key.id,
        level=key.level,
        workspace_id=key.workspace_id,
        provider=key.provider,
        label=key.label,
        base_url=key.base_url,
        hint=key.hint,
        has_secret=key.has_secret,
        readable=key.readable,
        usable=services.ai.key_allowed(key, settings),
        roles=[r for r in key.roles if r in ROLES],
        models=[_model_out(m) for m in key.models],
        default_model=key.default_model,
        created_at=key.created_at,
    )


def _unavailable() -> ApiError:
    return ApiError(
        status.HTTP_409_CONFLICT,
        "ai_unavailable",
        "AI is unavailable: the server has no master key (TRAMEO_AI_KEY)",
    )


def _key_not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "ai_key_not_found", "AI key not found")


async def _manageable(services: Services, user: SessionUser, key_id: UUID) -> KeyInfo:
    """A key the person may change: their own personal key, a workspace key they added
    while still an owner, a global key for administrators."""
    key = await services.ai.get_key(key_id)
    if key is None:
        raise _key_not_found()
    if key.level == "global":
        if user.user.is_admin:
            return key
    elif key.owner_id == user.user.id:
        if key.level == "personal":
            return key
        if key.workspace_id is not None:
            role = await services.access.workspace_role(user.user.id, key.workspace_id)
            if allows(role, "manage"):
                return key
    raise _key_not_found()


def _provider_error(exc: ProviderError) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "ai_provider_refused",
        f"The provider refused: {exc.reason}",
        {"reason": exc.reason},
    )


def _blocked(exc: BlockedAddress) -> ApiError:
    return ApiError(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "ai_address_blocked",
        "This address is on a private network: an administrator must allow it",
        {"host": exc.host},
    )


async def _models(
    services: Services,
    provider: Provider,
    base_url: str | None,
    secret: str | None,
    level: Level,
    settings: AiSettings,
    manual: str | None = None,
) -> list[ModelInfo]:
    try:
        return await services.ai.probe(provider, base_url, secret, level, settings)
    except ProviderError as exc:
        if provider == "custom" and manual:
            return [ModelInfo(manual, manual, PRESETS["custom"].context)]
        raise _provider_error(exc) from exc
    except BlockedAddress as exc:
        raise _blocked(exc) from exc


async def _names(services: Services, ids: list[UUID | None]) -> dict[UUID, str]:
    found = await services.identity.users_by_ids([i for i in ids if i is not None])
    return {uid: (info.name or "").strip() or info.email for uid, info in found.items()}


async def _usage_out(services: Services, lines: list[Any]) -> list[UsageOut]:
    names = await _names(services, [line.user_id for line in lines])
    return [
        UsageOut(
            user_id=line.user_id,
            name=names.get(line.user_id) if line.user_id else None,
            requests=line.requests,
            input_tokens=line.input_tokens,
            output_tokens=line.output_tokens,
        )
        for line in sorted(lines, key=lambda line: -(line.input_tokens + line.output_tokens))
    ]


# --- Meta and settings --------------------------------------------------------------------


@router.get("/ai", operation_id="aiMeta")
async def ai_meta(services: ServicesDep, user: CurrentUser) -> MetaOut:
    """Whether AI can be used on this instance, and the providers offered."""
    del user
    settings = await services.ai.settings()
    return MetaOut(
        available=services.ai.available,
        enabled=settings.enabled,
        providers=[
            ProviderOut(
                id=pid,
                label=preset.label,
                default_url=preset.base_url,
                key_required=preset.key_required,
                url_required=preset.base_url is None,
            )
            for pid, preset in PRESETS.items()
        ],
        owners_custom_urls=settings.owners_custom_urls,
        people_custom_urls=settings.people_custom_urls,
    )


def _settings_out(services: Services, settings: AiSettings) -> SettingsOut:
    return SettingsOut(available=services.ai.available, **settings.as_json())


@router.get("/admin/ai/settings", operation_id="getAiSettings")
async def get_settings(services: ServicesDep, admin: CurrentAdmin) -> SettingsOut:
    del admin
    return _settings_out(services, await services.ai.settings())


@router.put("/admin/ai/settings", operation_id="saveAiSettings")
async def save_settings(
    body: SettingsIn, services: ServicesDep, admin: CurrentAdmin
) -> SettingsOut:
    """Saves the instance settings. A change of the order of the levels is told to every
    account that added a workspace or personal key."""
    if sorted(body.order) != sorted(LEVELS):
        raise ApiError(422, "ai_bad_order", "The order must name each level once")
    for entry in body.allowed_networks:
        if len(entry) > 255:
            raise ApiError(422, "ai_bad_network", "Invalid host or network", {"entry": entry[:40]})
    previous = await services.ai.settings()
    settings = AiSettings.of(body.model_dump())
    await services.ai.save_settings(settings)
    if settings.order != previous.order:
        owners = await services.ai.key_owners(("workspace", "personal"))
        owners.discard(admin.user.id)
        await services.comments.notify(owners, "ai_key_order", admin.user.id)
    return _settings_out(services, settings)


@router.get("/ai/workspaces/{workspace_id}/settings", operation_id="getAiWorkspaceSettings")
async def get_workspace_settings(
    workspace_id: UUID, services: ServicesDep, user: CurrentUser
) -> WorkspaceSettingsOut:
    await require(services, user, workspace_id, "read")
    return WorkspaceSettingsOut(disabled=await services.ai.workspace_disabled(workspace_id))


@router.put("/ai/workspaces/{workspace_id}/settings", operation_id="saveAiWorkspaceSettings")
async def save_workspace_settings(
    workspace_id: UUID, body: WorkspaceSettingsIn, services: ServicesDep, user: CurrentUser
) -> WorkspaceSettingsOut:
    """Turns AI off (or on again) in a workspace, for every level of keys (owners)."""
    await require(services, user, workspace_id, "manage")
    await services.ai.set_workspace_disabled(workspace_id, body.disabled, user.user.id)
    return WorkspaceSettingsOut(disabled=body.disabled)


# --- Keys ---------------------------------------------------------------------------------


@router.get("/ai/keys", operation_id="listAiKeys")
async def list_keys(
    services: ServicesDep,
    user: CurrentUser,
    level: Annotated[Level, Query()],
    workspace_id: UUID | None = None,
) -> list[KeyOut]:
    """Personal keys of the account; workspace keys it added (owners); global keys
    (administrators)."""
    settings = await services.ai.settings()
    if level == "personal":
        keys = await services.ai.personal_keys(user.user.id)
    elif level == "workspace":
        if workspace_id is None:
            raise ApiError(422, "workspace_required", "Workspace required")
        await require(services, user, workspace_id, "manage")
        keys = await services.ai.workspace_keys(workspace_id, owner_id=user.user.id)
    else:
        if not user.user.is_admin:
            raise ApiError(status.HTTP_403_FORBIDDEN, "admin_only", "Reserved for administrators")
        keys = await services.ai.global_keys()
    return [_key_out(services, k, settings) for k in keys]


@router.post("/ai/keys", operation_id="addAiKey", status_code=201)
async def add_key(body: KeyIn, services: ServicesDep, user: CurrentUser) -> KeyOut:
    """Adds a key once the provider has listed its models with it."""
    if not services.ai.available:
        raise _unavailable()
    settings = await services.ai.settings()
    preset = PRESETS[body.provider]
    workspace_id: UUID | None = None
    if body.level == "global":
        if not user.user.is_admin:
            raise ApiError(status.HTTP_403_FORBIDDEN, "admin_only", "Reserved for administrators")
    elif body.level == "workspace":
        if body.workspace_id is None:
            raise ApiError(422, "workspace_required", "Workspace required")
        await require(services, user, body.workspace_id, "manage")
        workspace_id = body.workspace_id
    base_url: str | None = None
    if body.provider == "custom":
        if not body.base_url:
            raise ApiError(422, "ai_url_required", "A URL is required for a self-hosted model")
        allowed = (
            body.level == "global"
            or (body.level == "workspace" and settings.owners_custom_urls)
            or (body.level == "personal" and settings.people_custom_urls)
        )
        if not allowed:
            raise ApiError(
                status.HTTP_403_FORBIDDEN,
                "ai_custom_url_forbidden",
                "An administrator does not allow custom URLs here",
            )
        try:
            base_url = check_url(body.base_url)
        except InvalidUrl as exc:
            raise ApiError(422, "ai_bad_url", "Invalid URL") from exc
    secret = (body.secret or "").strip() or None
    if preset.key_required and not secret:
        raise ApiError(422, "ai_secret_required", "An API key is required")
    models = await _models(
        services, body.provider, base_url, secret, body.level, settings, body.model
    )
    roles: list[str] = [] if body.level == "personal" else list(body.roles or DEFAULT_ROLES)
    known = {m.id for m in models}
    try:
        key = await services.ai.add_key(
            level=body.level,
            workspace_id=workspace_id,
            owner_id=user.user.id,
            provider=body.provider,
            label=body.label,
            base_url=base_url,
            secret=secret,
            roles=roles,
            models=models,
            default_model=body.default_model if body.default_model in known else None,
        )
    except AiUnavailable as exc:
        raise _unavailable() from exc
    logger.info("AI key added: %s level, provider %s", key.level, key.provider)
    return _key_out(services, key, settings)


@router.patch("/ai/keys/{key_id}", operation_id="updateAiKey")
async def update_key(
    key_id: UUID, body: KeyPatch, services: ServicesDep, user: CurrentUser
) -> KeyOut:
    """Renames a key, changes who may use it, its default model, or replaces it."""
    key = await _manageable(services, user, key_id)
    settings = await services.ai.settings()
    changes = body.model_dump(exclude_unset=True)
    models = None
    secret = (body.secret or "").strip() or None
    if secret:
        models = await _models(services, key.provider, key.base_url, secret, key.level, settings)
    known = {m.id for m in (models or key.models)}
    default_model = changes.get("default_model")
    if default_model is not None and default_model not in known:
        raise ApiError(422, "ai_unknown_model", "Unknown model", {"model": default_model})
    try:
        updated = await services.ai.update_key(
            key.id,
            label=body.label,
            roles=None if key.level == "personal" or body.roles is None else list(body.roles),
            default_model=default_model,
            clear_default="default_model" in changes and default_model is None,
            secret=secret,
            models=models,
        )
    except AiUnavailable as exc:
        raise _unavailable() from exc
    if updated is None:
        raise _key_not_found()
    return _key_out(services, updated, settings)


@router.post("/ai/keys/{key_id}/models", operation_id="refreshAiKeyModels")
async def refresh_models(key_id: UUID, services: ServicesDep, user: CurrentUser) -> KeyOut:
    """Lists the models of a key again."""
    key = await _manageable(services, user, key_id)
    settings = await services.ai.settings()
    try:
        secret = await services.ai.key_secret(key.id)
    except Unreadable as exc:
        raise ApiError(409, "ai_key_unreadable", "This key cannot be read: enter it again") from exc
    models = await _models(services, key.provider, key.base_url, secret, key.level, settings)
    if key.provider == "custom" and not models:
        models = list(key.models)
    updated = await services.ai.update_key(key.id, models=models)
    if updated is None:
        raise _key_not_found()
    return _key_out(services, updated, settings)


@router.delete("/ai/keys/{key_id}", operation_id="deleteAiKey", status_code=204)
async def delete_key(key_id: UUID, services: ServicesDep, user: CurrentUser) -> None:
    key = await _manageable(services, user, key_id)
    await services.ai.delete_key(key.id)


@router.get("/ai/keys/{key_id}/usage", operation_id="aiKeyUsage")
async def key_usage(
    key_id: UUID,
    services: ServicesDep,
    user: CurrentUser,
    days: Annotated[int, Query(ge=1, le=366)] = 30,
) -> list[UsageOut]:
    """Tokens used with a key over the last days, per person."""
    key = await _manageable(services, user, key_id)
    return await _usage_out(services, await services.ai.usage(key_ids=[key.id], days=days))


@router.get("/ai/usage", operation_id="myAiUsage")
async def my_usage(
    services: ServicesDep,
    user: CurrentUser,
    days: Annotated[int, Query(ge=1, le=366)] = 30,
) -> list[UsageOut]:
    """The tokens this account used over the last days, whatever the key."""
    return await _usage_out(services, await services.ai.usage(user_id=user.user.id, days=days))


# --- Chat ---------------------------------------------------------------------------------


async def _context_pages(services: Services, page: Page | None) -> list[Page]:
    """The page and its child pages, in tree order, without the trashed ones."""
    if page is None or page.trashed_at is not None:
        return []
    pages = await services.documents.list_pages(page.workspace_id)
    children: dict[UUID | None, list[Page]] = {}
    for other in pages:
        if other.trashed_at is None:
            children.setdefault(other.parent_id, []).append(other)
    for siblings in children.values():
        siblings.sort(key=lambda p: (p.position, str(p.id)))
    found: list[Page] = []
    stack = [page]
    while stack and len(found) < MAX_CONTEXT_PAGES:
        current = stack.pop(0)
        found.append(current)
        stack[0:0] = children.get(current.id, [])
    return found


async def _markdown(services: Services, page: Page, pages: list[Page]) -> list[ContextPage]:
    root = await services.load_doc(root_doc_id(page.workspace_id))
    every = await services.documents.list_pages(page.workspace_id)
    titles = {str(p.id): p.title.strip() or tr("Untitled") for p in every}

    def aliases(other: str) -> list[str] | None:
        if other not in titles:
            return None
        entry = root_entry(root, UUID(other))
        return clean_aliases(entry.get("aliases")) if entry is not None else []

    loader = services.synced_loader(page.workspace_id)
    out: list[ContextPage] = []
    for item in pages:
        title = item.title.strip() or tr("Untitled")
        body = ""
        if item.kind == "page":
            doc = await services.load_doc(str(item.id))
            content: Node = fragment_to_json(doc.get(CONTENT, type=XmlFragment))
            content = await expand_synced(content, loader)
            body = services.blocks.to_markdown(content, titles.get, aliases)
        out.append(ContextPage(item.id, title, f"# {escape_markdown(title)}\n\n{body}".strip()))
    return out


async def _chat_page(services: Services, workspace_id: UUID, page_id: UUID | None) -> Page | None:
    if page_id is None:
        return None
    page = await services.documents.get_page(page_id)
    if page is None or page.workspace_id != workspace_id:
        raise ApiError(404, "page_not_found", "Page not found")
    return page


async def _chat_state(
    services: Services, user: SessionUser, workspace_id: UUID
) -> tuple[AiSettings, Role, list[KeyInfo], str | None]:
    _, role = await require(services, user, workspace_id, "read")
    settings = await services.ai.settings()
    if not services.ai.available:
        return settings, role, [], "no_master_key"
    if not settings.enabled:
        return settings, role, [], "instance_disabled"
    if await services.ai.workspace_disabled(workspace_id):
        return settings, role, [], "workspace_disabled"
    keys = await services.ai.usable_keys(user.user.id, workspace_id, role, settings)
    return settings, role, keys, None if keys else "no_key"


@router.get("/ai/chat", operation_id="aiChatStatus")
async def chat_status(
    services: ServicesDep,
    user: CurrentUser,
    workspace_id: Annotated[UUID, Query()],
    page_id: UUID | None = None,
) -> ChatStatusOut:
    """Whether the person can ask the chatbot here, with which keys, and which pages a
    question would send."""
    settings, _, keys, reason = await _chat_state(services, user, workspace_id)
    page = await _chat_page(services, workspace_id, page_id)
    pages = await _context_pages(services, page) if reason is None else []
    return ChatStatusOut(
        available=reason is None,
        reason=reason,  # type: ignore[arg-type]
        keys=[
            ChatKeyOut(
                id=k.id,
                label=k.label,
                provider=k.provider,
                level=k.level,
                models=[_model_out(m) for m in k.chat_models(settings)],
                model=(chosen.id if (chosen := k.pick_model(settings)) else None),
            )
            for k in keys
        ],
        pages=[ContextPageOut(id=p.id, title=p.title.strip() or tr("Untitled")) for p in pages],
    )


def _event(name: str, data: dict[str, Any]) -> bytes:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


async def _finish(
    services: Services,
    *,
    user: SessionUser,
    workspace_id: UUID,
    key: KeyInfo,
    model: str,
    feature: Feature,
    sent: list[str],
    text: str,
    usage: Usage | None,
    error: str | None,
    started: float,
) -> tuple[int, int]:
    """Records the usage of a request (estimated when the provider gave none, or when the
    person stopped it) and logs it, without its content. Returns the tokens."""
    if usage is None and (text or error == "stopped"):
        in_tokens = sum(estimate_tokens(part) for part in sent)
        out_tokens, estimated = estimate_tokens(text), True
    elif usage is not None:
        in_tokens, out_tokens, estimated = usage.input_tokens, usage.output_tokens, usage.estimated
    else:
        in_tokens = out_tokens = 0
        estimated = False
    if in_tokens or out_tokens:
        await services.ai.record_usage(
            user_id=user.user.id,
            workspace_id=workspace_id,
            key=key,
            model=model,
            feature=feature,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            estimated=estimated,
        )
    logger.info(
        "AI %s: %s key, provider %s, model %s, %d+%d tokens, %.1fs, %s",
        feature,
        key.level,
        key.provider,
        model,
        in_tokens,
        out_tokens,
        time.monotonic() - started,
        error or "ok",
    )
    return in_tokens, out_tokens


@router.post(
    "/ai/chat",
    operation_id="aiChat",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def chat(body: ChatIn, services: ServicesDep, user: CurrentUser) -> StreamingResponse:
    """Asks the chatbot. The answer comes as server-sent events: `meta` (conversation,
    key, model, pages sent), `delta` (text), then `done` (tokens) or `error` (reason)."""
    settings, _, keys, reason = await _chat_state(services, user, body.workspace_id)
    if reason is not None:
        raise ApiError(status.HTTP_409_CONFLICT, f"ai_{reason}", "AI is unavailable here")
    key = keys[0] if body.key_id is None else next((k for k in keys if k.id == body.key_id), None)
    if key is None:
        raise _key_not_found()
    model = key.pick_model(settings, body.model)
    if model is None:
        raise ApiError(422, "ai_unknown_model", "Unknown model", {"model": body.model or ""})
    page = await _chat_page(services, body.workspace_id, body.page_id)
    conversation = None
    history: list[Message] = []
    if body.conversation_id is not None:
        conversation = await services.ai.conversation(user.user.id, body.conversation_id)
        if conversation is None or conversation.workspace_id != body.workspace_id:
            raise ApiError(404, "ai_conversation_not_found", "Conversation not found")
        history = [
            Message("assistant" if m.role == "assistant" else "user", m.content)
            for m in await services.ai.messages(conversation.id)
        ]
    pages = await _context_pages(services, page)
    context = fit_pages(await _markdown(services, page, pages) if page else [], model.context)
    workspace = await services.workspaces.get(body.workspace_id)
    language = language_of(user.user.preferences.locale) or current_language()
    system = system_prompt(language, context, workspace.name if workspace else "")
    messages = fit_history(history, body.message, model.context)
    if conversation is None:
        conversation = await services.ai.start_conversation(
            user.user.id, body.workspace_id, page.id if page else None, body.message
        )
    sent = [p.id for p in context.pages]
    await services.ai.add_message(conversation.id, "user", body.message, pages=sent)
    titles = {p.id: p.title for p in context.pages}

    async def events() -> AsyncIterator[bytes]:
        started = time.monotonic()
        written: list[str] = []
        usage = None
        error: str | None = None
        yield _event(
            "meta",
            {
                "conversation_id": str(conversation.id),
                "key_id": str(key.id),
                "model": model.id,
                "pages": [{"id": str(i), "title": titles[i]} for i in sent],
                "truncated": context.truncated,
            },
        )
        try:
            async for event in services.ai.stream(key, model.id, system, messages, settings):
                if isinstance(event, Delta):
                    written.append(event.text)
                    yield _event("delta", {"text": event.text})
                else:
                    usage = event.usage
        except ProviderError as exc:
            error = exc.reason
        except BlockedAddress:
            error = "address_blocked"
        except Unreadable:
            error = "key_unreadable"
        except BaseException:
            error = "stopped"
            raise
        finally:
            with anyio.CancelScope(shield=True):
                text = "".join(written)
                if text or error:
                    await services.ai.add_message(
                        conversation.id, "assistant", text, model=model.id, error=error
                    )
                in_tokens, out_tokens = await _finish(
                    services,
                    user=user,
                    workspace_id=body.workspace_id,
                    key=key,
                    model=model.id,
                    feature="chat",
                    sent=[system, *(m.content for m in messages)],
                    text=text,
                    usage=usage,
                    error=error,
                    started=started,
                )
        if error is not None:
            yield _event("error", {"reason": error})
        else:
            yield _event(
                "done",
                {"input_tokens": in_tokens, "output_tokens": out_tokens},
            )

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --- Writing a page -----------------------------------------------------------------------


async def _write_target(services: Services, workspace_id: UUID, page_id: UUID) -> Page:
    page = await services.documents.get_page(page_id)
    if page is None or page.workspace_id != workspace_id or page.kind != "page":
        raise ApiError(404, "page_not_found", "Page not found")
    return page


async def _write_context(services: Services, page: Page) -> list[Page]:
    """The parent page of the page to write and its other child pages."""
    if page.parent_id is None:
        return []
    parent = await services.documents.get_page(page.parent_id)
    return [p for p in await _context_pages(services, parent) if p.id != page.id]


class _TitleResolver:
    """`[[Title]]` links of the answer, to the pages of the workspace with that title."""

    def __init__(self, pages: list[Page]) -> None:
        self._by_title: dict[str, Page] = {}
        for page in pages:
            if page.trashed_at is None and page.title.strip():
                self._by_title.setdefault(page.title.strip().casefold(), page)

    def page(self, target: str) -> PageTarget | None:
        found = self._by_title.get(target.strip().casefold())
        return PageTarget(found.id, found.title.strip()) if found else None

    def file(self, target: str) -> None:
        return None


def answer_blocks(text: str, pages: list[Page]) -> list[Node]:
    """The blocks of a written page, from its Markdown (the converter of the import)."""
    body = text.strip()
    # A model may wrap the whole page in a code fence despite the prompt.
    fence = body.split("\n", 1)
    if len(fence) == 2 and fence[0].strip() in ("```", "```markdown", "```md"):
        body = fence[1].removesuffix("```").rstrip()
    outcome = markdown_to_blocks(body, _TitleResolver(pages), MarkdownOptions(origin="ai"))
    content: list[Node] = outcome.doc.get("content", [])
    return content


async def _write_state(
    services: Services, user: SessionUser, workspace_id: UUID
) -> tuple[AiSettings, list[KeyInfo], str | None]:
    settings, role, keys, reason = await _chat_state(services, user, workspace_id)
    # The role first: a reader would not write even with a key.
    if reason in (None, "no_key") and not allows(role, "write"):
        return settings, [], "read_only"
    return settings, keys, reason


@router.get("/ai/write", operation_id="aiWriteStatus")
async def write_status(
    services: ServicesDep,
    user: CurrentUser,
    workspace_id: Annotated[UUID, Query()],
    page_id: Annotated[UUID, Query()],
) -> WriteStatusOut:
    """Whether the person can have this page written here, with which keys, and which pages
    the context would send."""
    settings, keys, reason = await _write_state(services, user, workspace_id)
    page = await _write_target(services, workspace_id, page_id)
    pages = await _write_context(services, page) if reason is None else []
    return WriteStatusOut(
        available=reason is None,
        reason=reason,  # type: ignore[arg-type]
        keys=[
            ChatKeyOut(
                id=k.id,
                label=k.label,
                provider=k.provider,
                level=k.level,
                models=[_model_out(m) for m in k.chat_models(settings)],
                model=(chosen.id if (chosen := k.pick_model(settings, None, "write")) else None),
            )
            for k in keys
        ],
        pages=[ContextPageOut(id=p.id, title=p.title.strip() or tr("Untitled")) for p in pages],
    )


@router.post(
    "/ai/write",
    operation_id="aiWrite",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def write(body: WriteIn, services: ServicesDep, user: CurrentUser) -> StreamingResponse:
    """Writes a page as a proposal. Server-sent events: `meta` (key, model, pages sent),
    `delta` (Markdown), then `done` (tokens and the blocks to insert) or `error` (reason).
    Nothing is written to the page: the person's editor inserts the blocks if they accept."""
    settings, key, model = await _proposal_key(services, user, body, "write")
    page = await _write_target(services, body.workspace_id, body.page_id)
    pages = await _write_context(services, page) if body.context else []
    context = fit_pages(await _markdown(services, page, pages) if pages else [], model.context)
    workspace = await services.workspaces.get(body.workspace_id)
    language = language_of(user.user.preferences.locale) or current_language()
    system = write_prompt(language, context, workspace.name if workspace else "", page.title)
    return await _blocks_stream(
        services,
        user=user,
        workspace_id=body.workspace_id,
        settings=settings,
        key=key,
        model=model,
        feature="write",
        system=system,
        request=body.prompt,
        meta={
            "pages": [{"id": str(p.id), "title": p.title} for p in context.pages],
            "truncated": context.truncated,
        },
    )


async def _proposal_key(
    services: Services, user: SessionUser, body: WriteIn | EditIn, feature: Feature
) -> tuple[AiSettings, KeyInfo, ModelInfo]:
    """The settings, key and model of a proposal, once the person may change pages here."""
    settings, keys, reason = await _write_state(services, user, body.workspace_id)
    if reason is not None:
        code = "role_forbidden" if reason == "read_only" else f"ai_{reason}"
        raise ApiError(
            status.HTTP_403_FORBIDDEN if reason == "read_only" else status.HTTP_409_CONFLICT,
            code,
            "AI is unavailable here",
        )
    key = keys[0] if body.key_id is None else next((k for k in keys if k.id == body.key_id), None)
    if key is None:
        raise _key_not_found()
    model = key.pick_model(settings, body.model, feature)
    if model is None:
        raise ApiError(422, "ai_unknown_model", "Unknown model", {"model": body.model or ""})
    return settings, key, model


async def _blocks_stream(
    services: Services,
    *,
    user: SessionUser,
    workspace_id: UUID,
    settings: AiSettings,
    key: KeyInfo,
    model: ModelInfo,
    feature: Feature,
    system: str,
    request: str,
    meta: dict[str, Any],
) -> StreamingResponse:
    """Streams a proposal as Markdown, then its blocks: `meta`, `delta`… then `done` with
    the tokens and the blocks, or `error`."""
    messages = [Message("user", request)]
    every = await services.documents.list_pages(workspace_id)

    async def events() -> AsyncIterator[bytes]:
        started = time.monotonic()
        written: list[str] = []
        usage = None
        error: str | None = None
        yield _event("meta", {"key_id": str(key.id), "model": model.id, **meta})
        try:
            async for event in services.ai.stream(key, model.id, system, messages, settings):
                if isinstance(event, Delta):
                    written.append(event.text)
                    yield _event("delta", {"text": event.text})
                else:
                    usage = event.usage
        except ProviderError as exc:
            error = exc.reason
        except BlockedAddress:
            error = "address_blocked"
        except Unreadable:
            error = "key_unreadable"
        except BaseException:
            error = "stopped"
            raise
        finally:
            with anyio.CancelScope(shield=True):
                in_tokens, out_tokens = await _finish(
                    services,
                    user=user,
                    workspace_id=workspace_id,
                    key=key,
                    model=model.id,
                    feature=feature,
                    sent=[system, request],
                    text="".join(written),
                    usage=usage,
                    error=error,
                    started=started,
                )
        if error is not None:
            yield _event("error", {"reason": error})
            return
        text = "".join(written)
        if not text.strip():
            yield _event("error", {"reason": "bad_answer"})
            return
        yield _event(
            "done",
            {
                "input_tokens": in_tokens,
                "output_tokens": out_tokens,
                "blocks": answer_blocks(text, every),
            },
        )

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --- Editing a passage or a page ------------------------------------------------------------


@router.get("/ai/edit", operation_id="aiEditStatus")
async def edit_status(
    services: ServicesDep,
    user: CurrentUser,
    workspace_id: Annotated[UUID, Query()],
) -> WriteStatusOut:
    """Whether the person can have pages edited here, and with which keys."""
    settings, keys, reason = await _write_state(services, user, workspace_id)
    return WriteStatusOut(
        available=reason is None,
        reason=reason,  # type: ignore[arg-type]
        keys=[
            ChatKeyOut(
                id=k.id,
                label=k.label,
                provider=k.provider,
                level=k.level,
                models=[_model_out(m) for m in k.chat_models(settings)],
                model=(chosen.id if (chosen := k.pick_model(settings, None, "edit")) else None),
            )
            for k in keys
        ],
        pages=[],
    )


@router.post(
    "/ai/edit",
    operation_id="aiEdit",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def edit(body: EditIn, services: ServicesDep, user: CurrentUser) -> StreamingResponse:
    """Rewrites a passage or a page, sent as Markdown by the person's editor, as a proposal.
    Same events as writing a page; nothing is written to the page."""
    settings, key, model = await _proposal_key(services, user, body, "edit")
    page = await _write_target(services, body.workspace_id, body.page_id)
    instruction = EDIT_ACTIONS[body.action] if body.action else (body.instruction or "").strip()
    if not instruction:
        raise ApiError(422, "ai_instruction_required", "An instruction is required")
    if estimate_tokens(body.markdown) > model.context // 3:
        raise ApiError(422, "ai_text_too_long", "Text too long for this model")
    system = edit_prompt(page.title, body.scope)
    request = f"{instruction}\n\n<text>\n{body.markdown}\n</text>"
    return await _blocks_stream(
        services,
        user=user,
        workspace_id=body.workspace_id,
        settings=settings,
        key=key,
        model=model,
        feature="edit",
        system=system,
        request=request,
        meta={"pages": [], "truncated": False},
    )


@router.get("/ai/conversations", operation_id="listAiConversations")
async def list_conversations(
    services: ServicesDep, user: CurrentUser, workspace_id: Annotated[UUID, Query()]
) -> list[ConversationOut]:
    """The person's own conversations in a workspace, the latest first."""
    await require(services, user, workspace_id, "read")
    return [
        _conversation_out(c) for c in await services.ai.conversations(user.user.id, workspace_id)
    ]


def _conversation_out(c: Any) -> ConversationOut:
    return ConversationOut(
        id=c.id,
        workspace_id=c.workspace_id,
        page_id=c.page_id,
        title=c.title,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


@router.get("/ai/conversations/{conversation_id}", operation_id="getAiConversation")
async def get_conversation(
    conversation_id: UUID, services: ServicesDep, user: CurrentUser
) -> ConversationDetailOut:
    """A conversation and its messages: only its author finds it."""
    found = await services.ai.conversation(user.user.id, conversation_id)
    if found is None:
        raise ApiError(404, "ai_conversation_not_found", "Conversation not found")
    await require(services, user, found.workspace_id, "read")
    return ConversationDetailOut(
        conversation=_conversation_out(found),
        messages=[
            MessageOut(
                id=m.id,
                role="assistant" if m.role == "assistant" else "user",
                content=m.content,
                pages=list(m.pages),
                model=m.model,
                error=m.error,
                created_at=m.created_at,
            )
            for m in await services.ai.messages(found.id)
        ],
    )


@router.delete(
    "/ai/conversations/{conversation_id}", operation_id="deleteAiConversation", status_code=204
)
async def delete_conversation(
    conversation_id: UUID, services: ServicesDep, user: CurrentUser
) -> None:
    if not await services.ai.delete_conversation(user.user.id, conversation_id):
        raise ApiError(404, "ai_conversation_not_found", "Conversation not found")
