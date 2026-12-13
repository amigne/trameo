"""Incoming webhooks of automations (#215): another service starts an automation by
calling its secret URL, `POST /api/v1/hooks/<secret>`.

The secret is in the URL; the automation may also require a signature of the body (the
scheme of the outgoing webhooks, #223) or a personal token (#212) of a member who can
write in its workspace. Every refusal gets the same answer, so that a caller learns
nothing about an automation without its secret.
"""

import json
import time
from typing import Any
from urllib.parse import parse_qsl

from fastapi import APIRouter, Request, status
from pydantic import BaseModel

from trameo.api.errors import ApiError
from trameo.api.security import RateLimiter, ServicesDep, client_ip
from trameo.api.security import _known_ip as known_ip
from trameo.automations import WEBHOOK_RECEIVED, Refused
from trameo.core.webhooks import SIGNATURE_HEADER, verify

router = APIRouter(tags=["automations"])

MAX_BODY = 64 * 1024
ip_limiter = RateLimiter(limit=120, window=60)
hook_limiter = RateLimiter(limit=60, window=60)


class HookAccepted(BaseModel):
    accepted: bool
    run_id: str | None = None
    reason: str | None = None


def _refused() -> ApiError:
    return ApiError(status.HTTP_403_FORBIDDEN, "hook_refused", "Refused")


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization")
    if header is None:
        return None
    scheme, _, value = header.strip().partition(" ")
    return value.strip() if scheme.lower() == "bearer" else None


async def _body(request: Request) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > MAX_BODY:
        raise ApiError(status.HTTP_413_CONTENT_TOO_LARGE, "hook_too_large", "Body too large")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY:
            raise ApiError(status.HTTP_413_CONTENT_TOO_LARGE, "hook_too_large", "Body too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _parse(raw: bytes, content_type: str) -> Any:
    """JSON (also without its content type), a form, or else the text."""
    if not raw.strip():
        return {}
    if "application/x-www-form-urlencoded" in content_type:
        return dict(parse_qsl(raw.decode("utf-8", errors="replace"), keep_blank_values=True))
    try:
        return json.loads(raw)
    except ValueError as exc:
        if "json" in content_type:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST, "hook_invalid_body", "The body is not valid JSON"
            ) from exc
        return raw.decode("utf-8", errors="replace")


@router.post(
    "/hooks/{secret}",
    operation_id="callAutomationHook",
    status_code=status.HTTP_202_ACCEPTED,
    responses={403: {"description": "Refused: unknown URL, wrong signature or token."}},
)
async def call_hook(secret: str, request: Request, services: ServicesDep) -> HookAccepted:
    """Starts the automation whose URL this is, with `{{trigger.body}}` (the JSON body, a
    form, or the text) and `{{trigger.query}}` (the query string)."""
    ip = client_ip(request)
    if ip_limiter.attempt(f"ip:{ip}") is None or hook_limiter.attempt(f"hook:{secret}") is None:
        raise ApiError(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_requests", "Too many calls")
    raw = await _body(request)
    automations = services.automations
    automation = await automations.by_hook(secret)
    if automation is None or automation.trigger.get("type") != WEBHOOK_RECEIVED:
        raise _refused()
    config = dict(automation.trigger.get("config") or {})
    check = config.get("check") or "url"
    triggered_by = None
    if check == "signature":
        try:
            key = automations.reveal(automation.id, config.get("secret"))
        except Exception as exc:
            raise _refused() from exc
        header = request.headers.get(SIGNATURE_HEADER)
        if not key or not header or not verify(str(key), raw, header, now=int(time.time())):
            raise _refused()
    elif check == "token":
        token = _bearer(request)
        user = await services.tokens.resolve(token, known_ip(request)) if token else None
        if user is None or (user.token is not None and user.token.read_only):
            raise _refused()
        # A token limited to some workspaces reaches only their automations (#361).
        scope = user.token.workspaces if user.token is not None else None
        if scope is not None and automation.workspace_id not in scope:
            raise _refused()
        if not await automations.rights.allows(user.user.id, automation.workspace_id, "write"):
            raise _refused()
        triggered_by = user.user.id
    data = {
        "body": _parse(raw, request.headers.get("content-type", "")),
        "query": dict(request.query_params),
    }
    try:
        run = await automations.start(automation.id, data, triggered_by=triggered_by)
    except Refused as exc:  # pragma: no cover - only page triggers refuse to start
        raise _refused() from exc
    if run is None:  # pragma: no cover - only a change (with a key) can start nothing
        raise _refused()
    if run.state != "queued":
        # The caller holds the secret: it may know why nothing ran (paused, over its rate).
        return HookAccepted(accepted=False, run_id=str(run.id), reason=run.reason)
    return HookAccepted(accepted=True, run_id=str(run.id))
