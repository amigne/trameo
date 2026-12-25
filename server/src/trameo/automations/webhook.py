"""The "Call a webhook" action (#214): an HTTP request to an outside service, with a JSON
body built from the run's variables, optionally signed as the webhook channel's (#223).

The body is written as JSON with {{variables}} in its values; it is parsed first, then its
variables replaced, so a title with quotes keeps the JSON valid and `"{{trigger.n}}"` alone
keeps the type of its value. Without a body, a default one describes the run.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import httpx

from trameo.automations.registry import Action, Setting, StepError
from trameo.automations.variables import TooLong, resolve
from trameo.core.network import AddressPolicy
from trameo.core.webhooks import (
    METHODS,
    WebhookError,
    check_url,
    parse_header_lines,
    send_json,
)

if TYPE_CHECKING:
    from trameo.automations.service import Context

WEBHOOK = "core.webhook"
EVENT = "automation.run"


def default_body(context: Context) -> dict[str, Any]:
    return {
        "event": EVENT,
        "automation": {"id": str(context.automation_id), "name": context.automation_name},
        "run_id": str(context.run_id),
        "workspace_id": str(context.workspace_id),
        "trigger": context.variables.get("trigger") or {},
        "steps": context.variables.get("steps") or {},
    }


def webhook_action(
    policy: AddressPolicy, transport: httpx.AsyncBaseTransport | None = None
) -> Action:
    """The action, reaching the addresses `policy` allows (`transport`: the tests')."""

    async def run(context: Context, config: dict[str, Any]) -> dict[str, Any]:
        try:
            url = check_url(str(config.get("url") or ""))
        except ValueError as exc:
            raise StepError("The URL is not valid: http(s), without a user name.") from exc
        method = str(config.get("method") or "POST")
        if method not in METHODS:
            raise StepError("Unknown HTTP method.")
        try:
            headers = parse_header_lines(str(config.get("headers") or ""))
        except ValueError as exc:
            raise StepError(
                "The headers are not valid: one “Name: value” per line, at most ten."
            ) from exc
        payload: Any = None
        if method != "GET":
            text = str(config.get("body") or "").strip()
            if text:
                try:
                    payload = json.loads(text)
                except ValueError as exc:
                    raise StepError(f"The body is not valid JSON: {exc}.") from exc
                try:
                    payload = resolve(payload, context.variables, context.now)
                except TooLong as exc:
                    raise StepError("The body is too long once its variables are filled.") from exc
            else:
                payload = default_body(context)
        secret = config.get("secret")
        try:
            reply = await send_json(
                method,
                url,
                payload,
                policy=policy,
                headers=headers,
                secret=str(secret) if secret else None,
                transport=transport,
            )
        except WebhookError as exc:
            raise StepError(
                f"The call failed: {exc}.",
                temporary=exc.temporary,
                details={"status": exc.status} if exc.status else None,
            ) from exc
        return {"status": reply.status, "response": reply.body}

    return Action(
        WEBHOOK,
        "Call a webhook",
        "Sends an HTTP request to an outside service, with a JSON body.",
        settings=(
            Setting("url", "text", "URL", required=True, device_values=False),
            Setting("method", "choice", "Method", choices=METHODS),
            Setting("headers", "text", "Headers", device_values=False),
            Setting("body", "text", "Body (JSON)", variables=False),
            Setting("secret", "text", "Signing secret", secret=True, variables=False),
        ),
        outputs=("status", "response"),
        where="server",
        run=run,
        logged=("status",),
    )
