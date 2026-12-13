"""The "Call a webhook" action (#214): a templated, signed request; retries of a busy
receiver; permanent failures; the address guard."""

import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import MakeAccount
from trameo.automations import AutomationService, Draft, Limits, core_registry
from trameo.automations.webhook import WEBHOOK, webhook_action
from trameo.core.crypto import KeyBox
from trameo.core.network import AddressPolicy
from trameo.core.webhooks import SIGNATURE_HEADER, verify

SECRET = "s3cret"  # noqa: S105 - a test value


@dataclass
class Receiver:
    """A fake receiver: answers the statuses queued, then 200 with a JSON body."""

    statuses: list[int] = field(default_factory=list)
    requests: list[httpx.Request] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status = self.statuses.pop(0) if self.statuses else 200
        return httpx.Response(status, json={"id": "ticket-7", "ok": status < 300})


@dataclass
class Clock:
    now: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def receiver() -> Receiver:
    return Receiver()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def service(app: FastAPI, receiver: Receiver, clock: Clock) -> AutomationService:
    services = app.state.services
    registry = core_registry()
    registry.add_action(webhook_action(AddressPolicy.restricted([]), httpx.MockTransport(receiver)))
    return AutomationService(
        services.engine,
        registry,
        services.automations.rights,
        notifier=services.notifications,
        box=KeyBox(os.urandom(32)),
        limits=Limits(retries=(10, 60)),
        clock=clock,
    )


def _call(step_id: str = "call", **config: Any) -> dict[str, Any]:
    return {"id": step_id, "type": "action", "action": WEBHOOK, "config": config}


async def _run(
    service: AutomationService, make_account: MakeAccount, steps: list[Any], data: Any
) -> Any:
    owner = await make_account()
    automation = await service.create(
        UUID(owner.workspace_id),
        UUID(owner.user_id),
        Draft(name="Hook", trigger={"type": "core.manual"}, steps=steps),
    )
    run = await service.start(automation.id, data, triggered_by=UUID(owner.user_id))
    await service.run_due()
    return run, automation


async def test_templated_signed_call(
    service: AutomationService, receiver: Receiver, make_account: MakeAccount
) -> None:
    body = '{"title": "{{trigger.title}}", "n": "{{trigger.n}}", "text": "#{{trigger.n}}"}'
    steps = [
        _call(
            url="https://hooks.example.org/in",
            method="PUT",
            headers="X-Api-Key: k-{{trigger.n}}\n\nX-Other: 1",
            body=body,
            secret=SECRET,
        ),
        # The next step uses the reply of the first.
        _call("again", url="https://hooks.example.org/{{steps.call.response.id}}", method="GET"),
    ]
    run, automation = await _run(service, make_account, steps, {"title": 'He said "hi"', "n": 3})
    done = await service.get_run(run.id)
    assert done.state == "succeeded", done.log
    assert [(e["step"], e["result"], e.get("status")) for e in done.log] == [
        ("call", "ok", 200),
        ("again", "ok", 200),
    ]
    first, second = receiver.requests
    assert first.method == "PUT"
    assert json.loads(first.content) == {"title": 'He said "hi"', "n": 3, "text": "#3"}
    assert first.headers["X-Api-Key"] == "k-3"
    assert first.headers["Content-Type"] == "application/json"
    now = int(datetime.now(UTC).timestamp())
    assert verify(SECRET, first.content, first.headers[SIGNATURE_HEADER], now=now)
    assert not verify("other", first.content, first.headers[SIGNATURE_HEADER], now=now)
    assert second.method == "GET"
    assert str(second.url) == "https://hooks.example.org/ticket-7"
    assert second.content == b""
    assert SIGNATURE_HEADER not in second.headers
    # The secret is not shown back.
    shown = await service.get(automation.id)
    assert shown.steps[0]["config"]["secret"] != SECRET


async def test_default_body(
    service: AutomationService, receiver: Receiver, make_account: MakeAccount
) -> None:
    run, automation = await _run(
        service, make_account, [_call(url="https://hooks.example.org/in")], {"n": 1}
    )
    assert (await service.get_run(run.id)).state == "succeeded"
    sent = json.loads(receiver.requests[0].content)
    assert sent["event"] == "automation.run"
    assert sent["automation"] == {"id": str(automation.id), "name": "Hook"}
    assert sent["run_id"] == str(run.id)
    assert sent["trigger"] == {"n": 1}
    assert receiver.requests[0].method == "POST"


async def test_busy_receiver_is_retried_then_reported(
    service: AutomationService, receiver: Receiver, clock: Clock, make_account: MakeAccount
) -> None:
    receiver.statuses = [503, 503, 503]
    run, _ = await _run(service, make_account, [_call(url="https://hooks.example.org/in")], {})
    assert (await service.get_run(run.id)).state == "waiting"
    for delay in (10, 60):
        clock.now += timedelta(seconds=delay)
        await service.run_due()
    done = await service.get_run(run.id)
    assert done.state == "failed"
    assert done.error == "The call failed: HTTP 503."
    assert [(e["attempt"], e["status"]) for e in done.log] == [(1, 503), (2, 503), (3, 503)]
    assert len(receiver.requests) == 3


async def test_busy_then_answering(
    service: AutomationService, receiver: Receiver, clock: Clock, make_account: MakeAccount
) -> None:
    receiver.statuses = [429]
    run, _ = await _run(service, make_account, [_call(url="https://hooks.example.org/in")], {})
    clock.now += timedelta(seconds=10)
    await service.run_due()
    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert [e["result"] for e in done.log] == ["error", "ok"]


@pytest.mark.parametrize(
    ("config", "error"),
    [
        ({"url": "https://hooks.example.org/in", "body": "{oops"}, "The body is not valid JSON"),
        ({"url": "ftp://hooks.example.org/in"}, "The URL is not valid"),
        ({"url": "https://hooks.example.org/in", "headers": "Host: x"}, "The headers"),
        ({"url": "https://hooks.example.org/gone"}, "The call failed: HTTP 404."),
    ],
)
async def test_permanent_failures(
    service: AutomationService,
    receiver: Receiver,
    make_account: MakeAccount,
    config: dict[str, Any],
    error: str,
) -> None:
    if config["url"].endswith("/gone"):
        receiver.statuses = [404]
    run, _ = await _run(service, make_account, [_call(**config)], {})
    done = await service.get_run(run.id)
    assert done.state == "failed"
    assert done.error is not None
    assert done.error.startswith(error)
    assert len(done.log) == 1


async def test_private_addresses_are_refused(app: FastAPI, make_account: MakeAccount) -> None:
    services = app.state.services
    registry = core_registry()
    registry.add_action(webhook_action(AddressPolicy.restricted([])))
    guarded = AutomationService(
        services.engine, registry, services.automations.rights, box=KeyBox(os.urandom(32))
    )
    run, _ = await _run(guarded, make_account, [_call(url="http://127.0.0.1:9/in")], {})
    done = await guarded.get_run(run.id)
    assert done.state == "failed"
    assert done.error == "The call failed: address not allowed: 127.0.0.1."


def test_the_app_offers_the_action(app: FastAPI) -> None:
    action = app.state.services.automations.registry.actions[WEBHOOK]
    assert [s.name for s in action.settings] == ["url", "method", "headers", "body", "secret"]
