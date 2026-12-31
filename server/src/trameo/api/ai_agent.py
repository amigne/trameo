"""The "Run an AI agent" action of automations (#97): an AI task on the server (a weekly
summary, a digest…) whose answer is written in a page.

The agent acts for the automation's acting account: it reads only the pages that account
may read, writes only where it may write, uses that account's AI keys and quotas, and its
writes show in the history as the automation's, like any other action.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any
from uuid import UUID

from trameo.ai import (
    BlockedAddress,
    Delta,
    Done,
    KeyInfo,
    Message,
    ProviderError,
    Unreadable,
    agent_prompt,
    fit_pages,
)
from trameo.ai.providers import estimate_tokens
from trameo.api import ai_context
from trameo.automations import Action, Context, Setting, StepError, carries
from trameo.core.i18n import current_language, language_of
from trameo.documents.automation_ops import (
    OperationError,
    insert_blocks,
    replace_content,
)

if TYPE_CHECKING:
    from trameo.api.automation_actions import PageActions
    from trameo.api.bootstrap import Services

logger = logging.getLogger(__name__)

AI_AGENT = "core.ai_agent"
MODES = ("append", "replace", "new_page")
MAX_PROMPT = 20_000
# Worth trying again later: the provider is busy or out of reach.
TEMPORARY = {"rate_limited", "timeout", "unreachable", "provider_error"}


def _uuid(value: object, what: str) -> UUID:
    try:
        return UUID(str(value))
    except ValueError as exc:
        raise StepError(f"The {what} is not valid.") from exc


def _restricted(level: str) -> str:
    """Why the agent stops at a page restricted for AI (#112)."""
    if level == "off":
        return "AI is turned off for this page."
    return "Only local models may read this page."


class AiAgent:
    def __init__(self, services: Services, pages: PageActions) -> None:
        self.services = services
        self.pages = pages

    async def _delegate(self, context: Context) -> UUID | None:
        """The author of an automation run for someone else: the agent then spends the
        author's keys and quota, and reads only what the author may read too, whoever the
        author is. So a member clicking an owner's button never spends their own personal
        keys for it (#709, #738). None when the run acts for its own author."""
        if context.acting_id == context.author_id:
            return None
        return context.author_id

    async def _payer(self, context: Context) -> UUID:
        return await self._delegate(context) or context.acting_id

    async def _readable(self, context: Context, page: UUID) -> bool:
        rights = self.services.automations.rights
        if not await rights.can(context.acting_id, page, "read"):
            return False
        author = await self._delegate(context)
        return author is None or await rights.can(author, page, "read")

    async def _key(self, context: Context, prefer_local: bool) -> tuple[Any, KeyInfo, Any]:
        """The settings, key and model the acting account (or the author, see `_delegate`)
        may use here: the first one, or the first of a local AI if there is one with
        `prefer_local`."""
        from trameo.api.v1.ai import _workspace_owners

        payer = await self._payer(context)
        ai = self.services.ai
        settings = await ai.settings()
        if not ai.available or not settings.enabled:
            raise StepError("AI is not available on this server.")
        if await ai.workspace_disabled(context.workspace_id):
            raise StepError("AI is turned off in this workspace.")
        role = await self.services.access.workspace_role(payer, context.workspace_id)
        if role is None:
            raise StepError("The account the automation acts for left the workspace.")
        keys = await ai.usable_keys(
            payer,
            context.workspace_id,
            role,
            settings,
            "write",
            workspace_authors=await _workspace_owners(self.services, context.workspace_id),
        )
        if not keys:
            raise StepError("No AI key can be used for this automation.")
        states = await ai.quota_states(payer, keys)
        first: tuple[Any, KeyInfo, Any] | None = None
        for key in keys:
            state = states.get(key.id)
            if state is None or not state.exhausted:
                model = key.pick_model(settings, None, "write")
                if model is None:
                    continue
                if not prefer_local or await ai_context.key_is_local(key):
                    return settings, key, model
                first = first or (settings, key, model)
        if first is None:
            raise StepError("The AI quota is used up.")
        return first

    async def _local_needed(self, context: Context, page_ids: list[object]) -> bool:
        """Whether something the agent reads is for local models only (#971)."""
        if carries(context.variables, "local_only"):
            return True
        for raw in page_ids:
            page = await self.services.documents.get_page(_uuid(raw, "page")) if raw else None
            if page is not None and not ai_context.allowed(page, False):
                return True
        return False

    async def _sources(
        self, context: Context, raw: object, context_tokens: int, local: bool
    ) -> Any:
        from trameo.api.v1.ai import _context_pages, _markdown

        if not raw:
            return fit_pages([], context_tokens)
        source_id = _uuid(raw, "page to read")
        await context.require_page(source_id, "read")
        if not await self._readable(context, source_id):
            raise StepError("The page to read cannot be read by the automation's author.")
        source = await self.services.documents.get_page(source_id)
        if source is not None and not ai_context.allowed(source, local):
            raise StepError(_restricted(source.ai_access))
        pages = await _context_pages(self.services, source)
        # Its subpages that the model may not read (#112) are left out.
        readable = [
            p for p in pages if ai_context.allowed(p, local) and await self._readable(context, p.id)
        ]
        if source is None or not readable:
            return fit_pages([], context_tokens)
        return fit_pages(await _markdown(self.services, source, readable, local), context_tokens)

    async def _ask(
        self,
        context: Context,
        settings: Any,
        key: KeyInfo,
        model: Any,
        system: str,
        prompt: str,
        *,
        local: bool,
    ) -> tuple[str, int, int]:
        started = time.monotonic()
        # Count the request while it runs, so one starting at the same time for the same
        # account sees it and cannot slip past an exhausted quota (#737). It is replaced
        # with the real cost once done, or dropped if it produced nothing.
        reservation = await self.services.ai.reserve_usage(
            user_id=await self._payer(context),
            workspace_id=context.workspace_id,
            key=key,
            model=model.id,
            feature="write",
            input_tokens=estimate_tokens(system) + estimate_tokens(prompt),
        )
        settled = False
        try:
            written: list[str] = []
            usage = None
            error: str | None = None
            try:
                async for event in self.services.ai.stream(
                    key, model.id, system, [Message("user", prompt)], settings, local=local
                ):
                    if isinstance(event, Delta):
                        written.append(event.text)
                    elif isinstance(event, Done):
                        usage = event.usage
            except ProviderError as exc:
                error = exc.reason
            except BlockedAddress:
                error = "address_blocked"
            except Unreadable:
                error = "key_unreadable"
            text = "".join(written)
            if usage is not None:
                in_tokens, out_tokens, estimated = (
                    usage.input_tokens,
                    usage.output_tokens,
                    usage.estimated,
                )
            elif text:
                in_tokens = estimate_tokens(system) + estimate_tokens(prompt)
                out_tokens, estimated = estimate_tokens(text), True
            else:
                in_tokens = out_tokens = 0
                estimated = False
            if in_tokens or out_tokens:
                await self.services.ai.settle_usage(
                    reservation,
                    key=key,
                    model=model.id,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    estimated=estimated,
                )
            else:
                await self.services.ai.drop_usage(reservation)
            settled = True
        finally:
            # A failure before the request settled (an unexpected error): do not leave the
            # reservation counting against the quota for good.
            if not settled:
                await self.services.ai.drop_usage(reservation)
        logger.info(
            "AI agent: %s key, provider %s, model %s, %d+%d tokens, %.1fs, %s",
            key.level,
            key.provider,
            model.id,
            in_tokens,
            out_tokens,
            time.monotonic() - started,
            error or "ok",
        )
        if error is not None:
            raise StepError(
                f"The AI provider failed: {error}.",
                temporary=error in TEMPORARY,
                details={"reason": error},
            )
        if not text.strip():
            raise StepError("The AI gave no answer.", temporary=True)
        return text, in_tokens, out_tokens

    async def run(self, context: Context, config: dict[str, Any]) -> dict[str, Any]:
        from trameo.api.v1.ai import answer_blocks

        prompt = str(config.get("prompt") or "").strip()[:MAX_PROMPT]
        if not prompt:
            raise StepError("Give the agent its task.")
        mode = str(config.get("mode") or "append")
        if mode not in MODES:
            raise StepError("Choose where the agent writes.")
        # Where it writes, checked before anything is sent to a provider.
        # The agent writes: one who may not write never makes the model run, nor spends a
        # key (#713).
        await context.require_workspace("write")
        target: UUID | None = None
        if mode != "new_page":
            target = self.pages._page(context, config)
            await context.require_page(target, "write")
            found = await self.services.documents.get_page(target)
            title = found.title if found is not None else ""
        else:
            found = None
            title = str(config.get("title") or "")
            if config.get("folder"):
                # The new page takes the setting of the folder it goes into; checked before
                # the model is asked (#710).
                folder = _uuid(config["folder"], "folder")
                await context.require_page(folder, "write")
                found = await self.services.documents.get_page(folder)
        trigger_page = (context.variables.get("trigger") or {}).get("page_id")
        settings, key, model = await self._key(
            context,
            await self._local_needed(
                context, [found.id if found else None, trigger_page, config.get("sources")]
            ),
        )
        local = await ai_context.key_is_local(key)
        if found is not None and not ai_context.allowed(found, local):
            raise StepError(_restricted(found.ai_access))
        # The trigger's page values reach the prompt through its variables (#714): if that
        # page is restricted for AI, the agent does not run, as for a source or the target.
        if trigger_page:
            triggered = await self.services.documents.get_page(_uuid(trigger_page, "trigger page"))
            if triggered is None and not local:
                raise StepError("The page that started the automation cannot be found.")
            if triggered is not None and not ai_context.allowed(triggered, local):
                raise StepError(_restricted(triggered.ai_access))
        # What a local model wrote earlier, in this run or in the one whose change started it,
        # may quote pages limited to local models, and reach the prompt through its variables.
        if not local and carries(context.variables, "local_only"):
            raise StepError("Only local models may continue after a step made by a local model.")
        sources = await self._sources(context, config.get("sources"), model.context, local)
        workspace = await self.services.workspaces.get(context.workspace_id)
        users = await self.services.identity.users_by_ids([context.acting_id])
        acting = users.get(context.acting_id)
        language = (
            language_of(acting.preferences.locale) if acting is not None else None
        ) or current_language()
        variables = await self.pages._variables(context, title)
        system = agent_prompt(
            language,
            sources,
            workspace.name if workspace else "",
            title,
            variables["date"],
            await ai_context.guidelines(self.services, context.workspace_id, local),
        )
        text, in_tokens, out_tokens = await self._ask(
            context, settings, key, model, system, prompt, local=local
        )
        if local:
            await context.mark("local_only")
        every = await self.services.documents.list_pages(context.workspace_id)
        blocks = [dict(block) for block in await asyncio.to_thread(answer_blocks, text, every)]
        if mode == "new_page":
            created = await self.pages.create(
                context,
                {
                    "title": title,
                    "folder": config.get("folder"),
                    "template": config.get("template"),
                },
            )
            target = UUID(created["page_id"])
            doc = await self.pages._copy(str(target))
            try:
                update = insert_blocks(doc, blocks, "end", "")
            except OperationError as exc:
                raise StepError(str(exc)) from exc
        elif mode == "replace":
            doc = await self.pages._copy(str(target))
            update = replace_content(doc, blocks)
        else:
            doc = await self.pages._copy(str(target))
            try:
                update = insert_blocks(doc, blocks, "end", "")
            except OperationError as exc:
                raise StepError(str(exc)) from exc
        if update is not None:
            await context.write(str(target), update)
        return {
            "page_id": str(target),
            "text": text,
            "input_tokens": in_tokens,
            "output_tokens": out_tokens,
            **({"local_only": True} if local else {}),
        }


def ai_agent_action(services: Services, pages: PageActions) -> Action:
    agent = AiAgent(services, pages)
    return Action(
        AI_AGENT,
        "Run an AI agent",
        "Gives a task to the AI, with pages it may read, and writes its answer in a page.",
        settings=(
            Setting("prompt", "text", "Task", required=True),
            Setting("sources", "page", "Pages it reads (with their subpages)"),
            Setting("mode", "choice", "Where it writes", choices=MODES),
            Setting("page", "page", "Page"),
            Setting("folder", "page", "Folder of the new page"),
            Setting("template", "page", "Template of the new page"),
            Setting("title", "text", "Title of the new page"),
        ),
        outputs=("page_id", "text", "input_tokens", "output_tokens"),
        where="server",
        logged=("page_id", "input_tokens", "output_tokens"),
        run=agent.run,
    )
