"""Incoming webhooks of automations (#215): the secret URL, its checks (signature,
personal token), the body as the trigger's data, and refusals that reveal nothing."""

import json
import os
import time
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import Account, MakeAccount
from trameo.api.v1 import hooks
from trameo.core.crypto import KeyBox
from trameo.core.webhooks import SIGNATURE_HEADER, sign
from trameo.documents.tree import read_tree

KEY = "hook-key"  # a test value


@pytest.fixture(autouse=True)
def _fresh_limits() -> None:
    hooks.ip_limiter._hits.clear()
    hooks.hook_limiter._hits.clear()


async def _automation(
    client: httpx.AsyncClient, owner: Account, config: dict[str, Any] | None = None
) -> dict[str, Any]:
    response = await client.post(
        f"/api/v1/workspaces/{owner.workspace_id}/automations",
        headers=owner.headers,
        json={
            "name": "From the form",
            "trigger": {"type": "core.webhook_received", "config": config or {}},
            "steps": [
                {
                    "id": "create",
                    "type": "action",
                    "action": "core.create_page",
                    "config": {"title": "Request: {{trigger.body.subject}}"},
                }
            ],
        },
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def _url(client: httpx.AsyncClient, owner: Account, automation_id: str) -> str:
    response = await client.post(f"/api/v1/automations/{automation_id}/hook", headers=owner.headers)
    assert response.status_code == 200, response.text
    url = str(response.json()["url"])
    assert url.startswith("http://test/api/v1/hooks/th_")
    return url.removeprefix("http://test")


async def _titles(app: FastAPI, owner: Account) -> list[str]:
    root = await app.state.services.load_doc(owner.root_doc_id)
    return [node.title for node in read_tree(root)]


async def test_a_call_creates_a_page(
    app: FastAPI, client: httpx.AsyncClient, alice: Account
) -> None:
    automation = await _automation(client, alice)
    assert automation["has_hook"] is False
    path = await _url(client, alice, automation["id"])
    listed = await client.get(f"/api/v1/automations/{automation['id']}", headers=alice.headers)
    assert listed.json()["has_hook"] is True

    called = await client.post(f"{path}?source=form", json={"subject": 'Printer "B2"'})
    assert called.status_code == 202, called.text
    assert called.json()["accepted"] is True
    services = app.state.services
    await services.automations.run_due()
    run = await services.automations.get_run(UUID(called.json()["run_id"]))
    assert run.state == "succeeded", (run.error, run.log)
    assert run.trigger_type == "core.webhook_received"
    # No person behind it: the author's rights.
    assert run.triggered_by is None
    assert str(run.acting_id) == alice.user_id
    assert 'Request: Printer "B2"' in await _titles(app, alice)

    runs = await client.get(f"/api/v1/automations/{automation['id']}/runs", headers=alice.headers)
    assert [r["id"] for r in runs.json()] == [called.json()["run_id"]]


async def test_a_new_url_replaces_the_old_one(client: httpx.AsyncClient, alice: Account) -> None:
    automation = await _automation(client, alice)
    old = await _url(client, alice, automation["id"])
    new = await _url(client, alice, automation["id"])
    assert old != new
    refused = await client.post(old, json={})
    unknown = await client.post("/api/v1/hooks/th_nothing-here", json={})
    garbage = await client.post("/api/v1/hooks/whatever", json={})
    # The same answer, whatever the reason.
    for response in (refused, unknown, garbage):
        assert response.status_code == 403
        assert response.json()["code"] == "hook_refused"
    assert (await client.post(new, json={})).status_code == 202


async def test_signature(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app.state.services.automations, "_box", KeyBox(os.urandom(32)))
    automation = await _automation(client, alice, {"check": "signature", "secret": KEY})
    # The secret is not shown back.
    assert automation["trigger"]["config"]["secret"] == {"secret": True}
    path = await _url(client, alice, automation["id"])
    body = json.dumps({"subject": "signed"}).encode()
    now = int(time.time())
    headers = {"Content-Type": "application/json"}

    unsigned = await client.post(path, content=body, headers=headers)
    wrong = await client.post(
        path, content=body, headers={**headers, SIGNATURE_HEADER: sign("other", body, now)}
    )
    old = await client.post(
        path, content=body, headers={**headers, SIGNATURE_HEADER: sign(KEY, body, now - 3600)}
    )
    for response in (unsigned, wrong, old):
        assert response.status_code == 403
        assert response.json()["code"] == "hook_refused"
    signed = await client.post(
        path, content=body, headers={**headers, SIGNATURE_HEADER: sign(KEY, body, now)}
    )
    assert signed.status_code == 202, signed.text


async def test_personal_token(
    client: httpx.AsyncClient, alice: Account, make_account: MakeAccount
) -> None:
    automation = await _automation(client, alice, {"check": "token"})
    path = await _url(client, alice, automation["id"])

    async def token_of(owner: Account, access: str = "write") -> str:
        response = await client.post(
            "/api/v1/me/tokens", headers=owner.headers, json={"name": "Hook", "access": access}
        )
        assert response.status_code == 201, response.text
        return str(response.json()["token"])

    mine = await token_of(alice)
    stranger = await token_of(await make_account())
    reader = await token_of(alice, "read")
    for headers in (
        {},
        {"Authorization": f"Bearer {stranger}"},
        {"Authorization": f"Bearer {reader}"},
    ):
        refused = await client.post(path, json={}, headers=headers)
        assert refused.status_code == 403, headers
    accepted = await client.post(path, json={}, headers={"Authorization": f"Bearer {mine}"})
    assert accepted.status_code == 202, accepted.text


async def test_a_token_limited_to_other_workspaces_is_refused(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """#361: the token's workspace limit applies to incoming webhooks too."""
    automation = await _automation(client, alice, {"check": "token"})
    path = await _url(client, alice, automation["id"])
    other = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "B"})
    assert other.status_code == 201, other.text

    async def limited_to(workspace_id: str) -> str:
        response = await client.post(
            "/api/v1/me/tokens",
            headers=alice.headers,
            json={"name": "Hook", "access": "write", "workspace_ids": [workspace_id]},
        )
        assert response.status_code == 201, response.text
        return str(response.json()["token"])

    elsewhere = await limited_to(other.json()["id"])
    refused = await client.post(path, json={}, headers={"Authorization": f"Bearer {elsewhere}"})
    assert refused.status_code == 403
    here = await limited_to(str(alice.workspace_id))
    accepted = await client.post(path, json={}, headers={"Authorization": f"Bearer {here}"})
    assert accepted.status_code == 202, accepted.text


async def test_bodies_and_limits(app: FastAPI, client: httpx.AsyncClient, alice: Account) -> None:
    automation = await _automation(client, alice)
    path = await _url(client, alice, automation["id"])
    services = app.state.services
    form = await client.post(path, data={"subject": "from a form"})
    assert form.status_code == 202
    run = await services.automations.get_run(UUID(form.json()["run_id"]))
    await services.automations.run_due()
    run = await services.automations.get_run(run.id)
    assert "Request: from a form" in await _titles(app, alice)

    broken = await client.post(path, content=b"{oops", headers={"Content-Type": "application/json"})
    assert broken.status_code == 400
    large = await client.post(path, content=b"x" * (hooks.MAX_BODY + 1))
    assert large.status_code == 413

    # Paused: the caller, who holds the secret, learns that nothing ran.
    await client.post(f"/api/v1/automations/{automation['id']}/pause", headers=alice.headers)
    paused = await client.post(path, json={})
    assert paused.status_code == 202
    assert paused.json() == {
        "accepted": False,
        "run_id": paused.json()["run_id"],
        "reason": "paused",
    }

    hooks.hook_limiter._hits.clear()
    for _ in range(hooks.hook_limiter.limit):
        hooks.hook_limiter.hit(f"hook:{path.rsplit('/', 1)[1]}")
    assert (await client.post(path, json={})).status_code == 429


async def test_only_for_hook_automations(client: httpx.AsyncClient, alice: Account) -> None:
    response = await client.post(
        f"/api/v1/workspaces/{alice.workspace_id}/automations",
        headers=alice.headers,
        json={"name": "Manual", "trigger": {"type": "core.manual"}, "steps": []},
    )
    hook = await client.post(
        f"/api/v1/automations/{response.json()['id']}/hook", headers=alice.headers
    )
    assert hook.status_code == 409
    assert hook.json()["code"] == "automation_not_hook"
