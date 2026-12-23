"""Button blocks that run an automation (#250): who may click, disabled states, a click
and its outcome, offline capability."""

import os
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, XmlFragment

from tests.conftest import Account, MakeAccount, attach_page
from trameo.api.v1.buttons import runs_offline
from trameo.automations import Refused
from trameo.blocks.content import write_fragment

pytestmark = pytest.mark.db


async def _write_button(services: Any, page_id: str, automation_id: str, allow: str) -> None:
    source = await services.load_doc(page_id)
    doc: Doc[Any] = Doc()
    doc.apply_update(source.get_update())
    before = doc.get_state()
    fragment = doc.get("content", type=XmlFragment)
    with doc.transaction():
        while len(fragment.children):
            del fragment.children[0]
        write_fragment(
            fragment,
            {
                "content": [
                    {
                        "type": "automationButton",
                        "attrs": {
                            "blockId": "b1",
                            "automation": automation_id,
                            "label": "Archive",
                            "allow": allow,
                        },
                    }
                ]
            },
        )
    await services.hub.apply_server_update(page_id, doc.get_update(before), None)


async def test_button(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    services = app.state.services
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "B"})
    workspace_id = made.json()["id"]
    editor = await make_account(workspace_id, "editor")
    viewer = await make_account(workspace_id, "viewer")
    page_id = await attach_page(os.environ["TRAMEO_DATABASE_URL"], workspace_id)
    created = await client.post(
        f"/api/v1/workspaces/{workspace_id}/automations",
        headers=admin.headers,
        json={
            "name": "Ping",
            "trigger": {"type": "core.manual"},
            "steps": [
                {
                    "id": "n",
                    "type": "action",
                    "action": "core.notify",
                    "config": {"to": ["trigger"], "title": "Clicked on {{trigger.page_id}}"},
                }
            ],
        },
    )
    automation_id = created.json()["id"]
    await _write_button(services, page_id, automation_id, "editors")
    url = f"/api/v1/pages/{page_id}/buttons/b1"

    as_editor = (await client.get(url, headers=editor.headers)).json()
    # A server-only automation: nothing of its steps reaches the device (#725).
    assert as_editor["definition"] is None
    assert (as_editor["can_click"], as_editor["name"], as_editor["offline"]) == (
        True,
        "Ping",
        False,
    )
    assert as_editor["can_see_log"] is False
    as_viewer = (await client.get(url, headers=viewer.headers)).json()
    assert (as_viewer["can_click"], as_viewer["reason"]) == (False, "no_right")
    refused = await client.post(f"{url}/run", headers=viewer.headers)
    assert refused.status_code == 403
    assert (
        await client.get(f"/api/v1/pages/{page_id}/buttons/nope", headers=editor.headers)
    ).status_code == 404

    await _write_button(services, page_id, automation_id, "readers")
    clicked = await client.post(f"{url}/run", headers=viewer.headers)
    assert clicked.status_code == 202, clicked.text
    run = clicked.json()
    await services.automations.run_due()
    outcome = await client.get(f"{url}/runs/{run['id']}", headers=viewer.headers)
    assert outcome.json()["state"] == "succeeded", outcome.text
    # Somebody else's run is not theirs to read.
    assert (await client.get(f"{url}/runs/{run['id']}", headers=editor.headers)).status_code == 404
    stored = await services.automations.get_run(UUID(run["id"]))
    assert stored.triggered_by == UUID(viewer.user_id)
    assert stored.acting_id == UUID(viewer.user_id)

    await client.post(f"/api/v1/automations/{automation_id}/pause", headers=admin.headers)
    paused = (await client.get(url, headers=viewer.headers)).json()
    assert (paused["can_click"], paused["reason"]) == (False, "paused")
    await client.delete(f"/api/v1/automations/{automation_id}", headers=admin.headers)
    gone = (await client.get(url, headers=admin.headers)).json()
    assert (gone["state"], gone["reason"]) == ("missing", "missing")


async def test_a_button_on_a_members_own_automation_is_private(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#726: a member who manages only their own automations (#211) can see the others',
    so a button pointing at one would let anyone run it. Only a full manager's automation
    is a button shared with others; a member's own automation stays private to its author."""
    services = app.state.services
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "P"})
    workspace_id = made.json()["id"]
    author = await make_account(workspace_id, "editor")
    other = await make_account(workspace_id, "editor")
    await client.put(
        f"/api/v1/workspaces/{workspace_id}/members/{author.user_id}/automations",
        headers=admin.headers,
        json={"granted": True},
    )
    created = await client.post(
        f"/api/v1/workspaces/{workspace_id}/automations",
        headers=author.headers,
        json={
            "name": "Mine",
            "trigger": {"type": "core.manual"},
            "steps": [
                {
                    "id": "n",
                    "type": "action",
                    "action": "core.notify",
                    "config": {"to": ["trigger"], "title": "Hi"},
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    page_id = await attach_page(os.environ["TRAMEO_DATABASE_URL"], workspace_id)
    await _write_button(services, page_id, created.json()["id"], "editors")
    url = f"/api/v1/pages/{page_id}/buttons/b1"

    author_view = (await client.get(url, headers=author.headers)).json()
    assert author_view["can_click"] is True
    # Another editor of the page cannot click a member's private automation, and gets
    # nothing of its steps; the owner, who is not its author, cannot either.
    for who in (other, admin):
        seen = (await client.get(url, headers=who.headers)).json()
        assert (seen["can_click"], seen["reason"], seen["definition"]) == (False, "no_right", None)
    assert (await client.post(f"{url}/run", headers=other.headers)).status_code == 403
    assert (await client.post(f"{url}/run", headers=author.headers)).status_code == 202


def test_runs_offline(app: FastAPI) -> None:
    services = app.state.services

    def info(steps: list[Any], mode: str = "online") -> Any:
        class Fake:
            pass

        fake = Fake()
        fake.steps = steps  # type: ignore[attr-defined]
        fake.offline_mode = mode  # type: ignore[attr-defined]
        return fake

    local = {"id": "a", "type": "action", "action": "core.create_page", "config": {}}
    server = {"id": "b", "type": "action", "action": "core.notify", "config": {}}
    assert runs_offline(services, info([local]))
    assert not runs_offline(services, info([server]))
    assert not runs_offline(services, info([local, server]))
    assert runs_offline(services, info([local, server], "partial"))
    branch = {"id": "c", "type": "if", "condition": {}, "then": [server], "else": []}
    assert not runs_offline(services, info([local, branch]))


def test_changes_to_an_existing_page_run_on_the_server(app: FastAPI) -> None:
    """A change an automation makes to an existing page is done by the server, so a device
    never applies it as the person's own edit: the history keeps it the automation's (#719).
    Creating a page stays runnable on a device (a new page, #246/#374)."""
    actions = app.state.services.automations.registry.actions
    where = {name: actions[name].where for name in actions}
    assert where["core.set_properties"] == "server"
    assert where["core.change_tags"] == "server"
    assert where["core.move_page"] == "server"
    assert where["core.insert_blocks"] == "server"
    assert where["core.check_tasks"] == "server"
    assert where["core.create_page"] == "both"


async def test_a_button_does_not_start_an_automation_acting_as_its_author(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#467: a schedule's runs act with its author's rights, so no button may start it."""
    services = app.state.services
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "B"})
    workspace_id = made.json()["id"]
    viewer = await make_account(workspace_id, "viewer")
    page_id = await attach_page(os.environ["TRAMEO_DATABASE_URL"], workspace_id)
    created = await client.post(
        f"/api/v1/workspaces/{workspace_id}/automations",
        headers=admin.headers,
        json={
            "name": "Nightly",
            "trigger": {"type": "core.schedule", "config": {"every": "day", "time": "03:00"}},
            "steps": [
                {
                    "id": "t",
                    "type": "action",
                    "action": "core.move_page",
                    "config": {"page": "{{trigger.page_id}}", "trash": True},
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    automation_id = created.json()["id"]
    assert created.json()["button"] is False
    await _write_button(services, page_id, automation_id, "readers")
    url = f"/api/v1/pages/{page_id}/buttons/b1"

    shown = (await client.get(url, headers=viewer.headers)).json()
    assert (shown["can_click"], shown["reason"]) == (False, "not_a_button")
    clicked = await client.post(f"{url}/run", headers=viewer.headers)
    assert clicked.status_code == 403, clicked.text
    device = await client.post(f"{url}/device-runs", headers=viewer.headers, json={})
    assert device.status_code in (403, 422), device.text
    # Even past the check of the button (its trigger changed in between), the run does not
    # start with the author's rights (#525).
    with pytest.raises(Refused) as refused:
        await services.automations.start(
            UUID(automation_id),
            {"page_id": page_id, "block_id": "b1", "via": "button"},
            triggered_by=UUID(viewer.user_id),
            personal_only=True,
        )
    assert refused.value.code == "not_a_button"
    await services.automations.run_due()
    assert await services.automations.runs(UUID(automation_id)) == []
    page = await services.documents.get_page(UUID(page_id))
    assert page is not None
    assert page.trashed_at is None

    listed = await client.get(
        f"/api/v1/workspaces/{workspace_id}/automations", headers=admin.headers
    )
    assert {a["name"]: a["button"] for a in listed.json()} == {"Nightly": False}


def test_device_steps_leave_out_server_settings(app: FastAPI) -> None:
    """A button gives the device what it runs, never the settings of the steps only the
    server runs (#725)."""
    from trameo.api.v1.buttons import _device_steps

    services = app.state.services
    local = {"id": "a", "type": "action", "action": "core.create_page", "config": {"x": 1}}
    hook = {
        "id": "b",
        "type": "action",
        "action": "core.webhook",
        "config": {"url": "https://hooks.example/T0K3N", "headers": "Authorization: Bearer s"},
    }
    branch = {"id": "c", "type": "if", "condition": {"k": 1}, "then": [hook], "else": [local]}
    steps = _device_steps(services, [local, hook, branch])
    assert steps[0]["config"] == {"x": 1}
    assert steps[1]["config"] == {}
    assert steps[2]["condition"] == {"k": 1}
    assert steps[2]["then"][0]["config"] == {}
    assert steps[2]["else"][0]["config"] == {"x": 1}
    assert "T0K3N" not in str(steps)
