"""Translating a page without changing it (#1017, ADR 0063)."""

import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

import anyio
from fastapi import APIRouter, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from trameo.ai import BlockedAddress, Delta, Done, Message, ProviderError, Unreadable
from trameo.ai.languages import RIGHT_TO_LEFT, TRANSLATION_LANGUAGES
from trameo.ai.providers import estimate_tokens
from trameo.ai.translation import (
    REQUEST_CHARS,
    StoredTranslation,
    TranslationStore,
    batches,
    translation_prompt,
    translation_request,
)
from trameo.api import ai_context
from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.page_translation import (
    PageTranslator,
    Source,
    Untranslatable,
    check_whole,
    encoded,
    kept_for,
    lock_of,
    source_of,
)
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.ai import (
    ChatKeyOut,
    Slot,
    _chat_state,
    _choose_key,
    _event,
    _finish,
    _holding,
    _keys_out,
    _write_target,
)
from trameo.documents.models import Page
from trameo.identity import SessionUser

router = APIRouter(tags=["ai"])

# Why AI cannot make a translation, when one already made can still be shown.
NO_KEY = ("no_key", "no_local_key")


class TranslationOut(BaseModel):
    """A page translated, as shown in place of the page."""

    language: str
    direction: Literal["ltr", "rtl"]
    title: str
    description: str
    content: str = Field(description="State of the Yjs document of the content, in base64.")
    created_at: datetime


class TranslationStatusOut(BaseModel):
    available: bool = Field(description="A new translation can be made.")
    reason: (
        Literal[
            "no_master_key",
            "instance_disabled",
            "workspace_disabled",
            "page_disabled",
            "no_key",
            "no_local_key",
        ]
        | None
    )
    keys: list[ChatKeyOut]
    languages: list[str]
    ready: list[str] = Field(description="Languages already translated, shown at once.")
    translation: TranslationOut | None = Field(
        description="The translation in the language asked for, unless the page changed since."
    )


class TranslateIn(BaseModel):
    workspace_id: UUID
    page_id: UUID
    language: str = Field(max_length=16)
    key_id: UUID | None = None
    model: str | None = Field(default=None, max_length=200)


def _out(translation: StoredTranslation) -> TranslationOut:
    return TranslationOut(
        language=translation.language,
        direction="rtl" if translation.language in RIGHT_TO_LEFT else "ltr",
        title=translation.title,
        description=translation.description,
        content=encoded(translation.content),
        created_at=translation.created_at,
    )


def _known(language: str) -> str:
    if language not in TRANSLATION_LANGUAGES:
        raise ApiError(422, "ai_unknown_language", "Unknown language", {"language": language})
    return language


@router.get("/ai/translation", operation_id="aiTranslationStatus")
async def translation_status(
    services: ServicesDep,
    user: CurrentUser,
    workspace_id: Annotated[UUID, Query()],
    page_id: Annotated[UUID, Query()],
    language: Annotated[str | None, Query(max_length=16)] = None,
) -> TranslationStatusOut:
    """Whether a page can be translated here, with which keys. With a language, also what is
    already translated. Never asks a model."""
    if language is not None:
        _known(language)
    page = await _write_target(services, workspace_id, page_id)
    settings, _, keys, reason = await _chat_state(services, user, workspace_id, "edit", page)
    ready: list[str] = []
    found = None
    # Where AI is turned off, not even what was translated before.
    if language is not None and (reason is None or reason in NO_KEY):
        store = TranslationStore(services.engine)
        source = await source_of(services, page)
        ready = await store.languages(page.id, source.digest, user.user.id)
        found = await store.get(page.id, language, source.digest, user.user.id)
    return TranslationStatusOut(
        available=reason is None,
        reason=reason,  # type: ignore[arg-type]
        keys=await _keys_out(services, user, keys, settings, "edit"),
        languages=list(TRANSLATION_LANGUAGES),
        ready=ready,
        translation=_out(found) if found else None,
    )


@router.post(
    "/ai/translation",
    operation_id="aiTranslate",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def translate(
    body: TranslateIn, services: ServicesDep, user: CurrentUser
) -> StreamingResponse:
    """Translates a page, or gives the translation already made. Server-sent events: `meta`
    (key, model), `progress` (texts done, out of how many), then `done` (the translation) or
    `error` (reason). Nothing is written to the page."""
    slot = Slot()
    try:
        return _holding(await _translate(body, services, user, slot), slot)
    except BaseException:
        slot.release()
        raise


async def _translate(
    body: TranslateIn, services: Services, user: SessionUser, slot: Slot
) -> StreamingResponse:
    language = _known(body.language)
    page = await _write_target(services, body.workspace_id, body.page_id)
    settings, _, keys, reason = await _chat_state(services, user, body.workspace_id, "edit", page)
    if reason is not None and reason not in NO_KEY:
        raise ApiError(status.HTTP_409_CONFLICT, f"ai_{reason}", "AI is unavailable here")
    store = TranslationStore(services.engine)
    source = await source_of(services, page)
    found = await store.get(page.id, language, source.digest, user.user.id)
    if found is not None:
        return _stream(_once(found))
    if reason is not None:
        raise ApiError(status.HTTP_409_CONFLICT, f"ai_{reason}", "AI is unavailable here")
    key = await _choose_key(services, user, keys, body.key_id, slot)
    model = key.pick_model(settings, body.model, "edit")
    if model is None:
        raise ApiError(422, "ai_unknown_model", "Unknown model", {"model": body.model or ""})
    local = await ai_context.key_is_local(key)
    system = translation_prompt(language)
    # Room for the request, its answer (twice as long in some languages) and the prompt.
    size = max(min(REQUEST_CHARS, model.context // 2), 500)

    async def ask(batch: list[tuple[int, str]]) -> str:
        """One request to the model, recorded like any other."""
        states = await services.ai.quota_states(user.user.id, [key])
        if (state := states.get(key.id)) is not None and state.exhausted:
            raise Untranslatable("quota_exceeded")
        request = translation_request(batch)
        if estimate_tokens(request) > model.context // 3:
            raise Untranslatable("page_too_long")
        started = time.monotonic()
        written: list[str] = []
        usage = None
        error: str | None = None
        try:
            async for event in services.ai.stream(
                key, model.id, system, [Message("user", request)], settings, local=local
            ):
                if isinstance(event, Delta):
                    written.append(event.text)
                elif isinstance(event, Done):
                    usage = event.usage
        except ProviderError as exc:
            error = exc.reason
            raise
        except BlockedAddress:
            error = "address_blocked"
            raise
        except Unreadable:
            error = "key_unreadable"
            raise
        except BaseException:
            error = "stopped"
            raise
        finally:
            with anyio.CancelScope(shield=True):
                await _finish(
                    services,
                    user=user,
                    workspace_id=body.workspace_id,
                    key=key,
                    model=model.id,
                    feature="edit",
                    sent=[system, request],
                    text="".join(written),
                    usage=usage,
                    error=error,
                    started=started,
                )
        return "".join(written)

    async def events() -> AsyncIterator[bytes]:
        yield _event("meta", {"key_id": str(key.id), "model": model.id})
        try:
            async with lock_of(page.id, language):
                current = await source_of(services, page)
                # Made by someone else while this request waited.
                ready = await store.get(page.id, language, current.digest, user.user.id)
                if ready is None:
                    await check_whole(services, page, current, local)
                    translator = PageTranslator(services, current, ask)
                    async for event in _passes(translator, size):
                        yield event
                    ready = translator.result(language, datetime.now(UTC))
                    await _keep(services, store, page, current, ready, kept_for(key, user.user.id))
            yield _done(ready)
        except Untranslatable as exc:
            yield _event("error", {"reason": exc.reason})
        except ProviderError as exc:
            yield _event("error", {"reason": exc.reason})
        except BlockedAddress:
            yield _event("error", {"reason": "address_blocked"})
        except Unreadable:
            yield _event("error", {"reason": "key_unreadable"})

    return _stream(events())


async def _passes(translator: PageTranslator, size: int) -> AsyncIterator[bytes]:
    """The requests of a page: all its texts, then those the model left out or broke, in
    shorter requests, then run by run."""

    def progress() -> bytes:
        return _event("progress", {"done": translator.done, "total": translator.total})

    yield progress()
    for length in (size, size // 4):
        for batch in batches(translator.texts, length):
            await translator.first_pass(batch)
            yield progress()
    for number in translator.texts:
        await translator.run_by_run(number)
        if number in translator.texts:
            # A translation is kept whole or not at all: no need to ask for the rest.
            raise Untranslatable("translation_incomplete")
        yield progress()


async def _keep(
    services: Services,
    store: TranslationStore,
    page: Page,
    source: Source,
    translation: StoredTranslation,
    owner: UUID | None,
) -> None:
    # The page may have been deleted for good meanwhile.
    if await services.documents.get_page(page.id) is not None:
        await store.put(page.id, source.digest, translation, owner)


def _done(translation: StoredTranslation) -> bytes:
    return _event("done", {"translation": _out(translation).model_dump(mode="json")})


async def _once(translation: StoredTranslation) -> AsyncIterator[bytes]:
    yield _done(translation)


def _stream(events: AsyncIterator[bytes]) -> StreamingResponse:
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
