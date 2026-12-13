"""Runs made on a device without a network (#246): the definition a device keeps, a run
sent at the reconnection, continued here from where the device stopped, never twice."""

import os
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import Account, MakeAccount, attach_page
from tests.test_buttons import _write_button

pytestmark = pytest.mark.db


async def _setup(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> dict[str, Any]:
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Off"})
    workspace_id = made.json()["id"]
    editor = await make_account(workspace_id, "editor")
    viewer = await make_account(workspace_id, "viewer")
    page_id = await attach_page(os.environ["TRAMEO_DATABASE_URL"], workspace_id)
    created = await client.post(
        f"/api/v1/workspaces/{workspace_id}/automations",
        headers=admin.headers,
        json={
            "name": "Prepare",
            "trigger": {"type": "core.manual"},
            "offline_mode": "partial",
            "steps": [
                {
                    "id": "create",
                    "type": "action",
                    "action": "core.create_page",
                    "config": {"title": "Prepared"},
                },
                {
                    "id": "tell",
                    "type": "action",
                    "action": "core.notify",
                    "config": {"to": ["trigger"], "title": "Ready: {{steps.create.page_id}}"},
                },
            ],
        },
    )
    assert created.status_code == 201, created.text
    automation = created.json()
    await _write_button(app.state.services, page_id, automation["id"], "editors")
    return {
        "editor": editor,
        "viewer": viewer,
        "admin": admin,
        "automation": automation,
        "url": f"/api/v1/pages/{page_id}/buttons/b1",
    }


def _run(definition_at: str, **fields: Any) -> dict[str, Any]:
    return {
        "id": str(uuid4()),
        "device": "Laptop",
        "started_at": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
        "definition_at": definition_at,
        "finished": False,
        "log": [{"step": "create", "type": "action", "result": "ok", "action": "core.create_page"}],
        "cursor": [{"path": [], "i": 1, "attempts": 0}],
        "variables": {"steps": {"create": {"page_id": "p-123"}}},
        **fields,
    }


async def _titles(client: httpx.AsyncClient, account: Account) -> list[str]:
    response = await client.get("/api/v1/notifications", headers=account.headers)
    return [n["title"] for n in response.json()["items"]]


async def test_a_partial_run_is_continued_once(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    ctx = await _setup(app, client, admin, make_account)
    editor, viewer = ctx["editor"], ctx["viewer"]
    button = (await client.get(ctx["url"], headers=editor.headers)).json()
    definition = button["definition"]
    assert [s["id"] for s in definition["steps"]] == ["create", "tell"]
    assert definition["offline_mode"] == "partial"
    assert "core.create_page" in definition["local_actions"]
    assert "core.notify" not in definition["local_actions"]
    # Only for those who can click.
    assert (await client.get(ctx["url"], headers=viewer.headers)).json()["definition"] is None

    body = _run(definition["updated_at"])
    sent = await client.post(f"{ctx['url']}/device-runs", headers=editor.headers, json=body)
    assert sent.status_code == 201, sent.text
    assert sent.json()["state"] == "queued"
    services = app.state.services
    await services.automations.run_due()
    run = await services.automations.get_run(sent.json()["id"])
    assert run.state == "succeeded", (run.error, run.log)
    assert run.device == "Laptop"
    assert [(e["step"], e["result"]) for e in run.log] == [("create", "ok"), ("tell", "ok")]
    assert "Ready: p-123" in await _titles(client, editor)

    # Sent again (a retry after a lost answer): the same run, not executed twice.
    again = await client.post(f"{ctx['url']}/device-runs", headers=editor.headers, json=body)
    assert again.status_code == 201
    assert again.json()["id"] == sent.json()["id"]
    await services.automations.run_due()
    assert (await _titles(client, editor)).count("Ready: p-123") == 1


async def test_finished_changed_and_refused_runs(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    ctx = await _setup(app, client, admin, make_account)
    editor, viewer = ctx["editor"], ctx["viewer"]
    services = app.state.services
    definition = (await client.get(ctx["url"], headers=editor.headers)).json()["definition"]
    path = f"{ctx['url']}/device-runs"

    done = await client.post(
        path,
        headers=editor.headers,
        json=_run(definition["updated_at"], finished=True, cursor=[]),
    )
    assert done.json()["state"] == "succeeded"
    recorded = await services.automations.get_run(done.json()["id"])
    assert [e["step"] for e in recorded.log] == ["create"]

    changed = await client.post(
        path,
        headers=editor.headers,
        json=_run((datetime.now(UTC) - timedelta(days=1)).isoformat()),
    )
    assert (changed.json()["state"], changed.json()["reason"]) == ("stopped", "changed")

    refused = await client.post(path, headers=viewer.headers, json=_run(definition["updated_at"]))
    assert refused.status_code == 403

    automation_id = ctx["automation"]["id"]
    await client.post(f"/api/v1/automations/{automation_id}/pause", headers=admin.headers)
    paused = await client.post(path, headers=editor.headers, json=_run(definition["updated_at"]))
    assert paused.status_code == 403
