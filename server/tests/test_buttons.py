"""Button blocks that run an automation (#250): who may click, disabled states, a click
and its outcome, offline capability."""

import os
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, XmlElement, XmlFragment

from tests.conftest import Account, MakeAccount, attach_page
from trameo.api.v1.buttons import runs_offline
from trameo.automations import Refused
from trameo.blocks.content import write_fragment

pytestmark = pytest.mark.db


async def _write_button(services: Any, page_id: str, automation_id: str, allow: str) -> None:
    """A button chosen by the automation's author."""
    automation = await services.automations.get(UUID(automation_id))
    await services.automations.link_button(automation.id, "b1", automation.author_id, UUID(page_id))
    await _place_button(services, page_id, automation_id, allow)


async def _place_button(services: Any, page_id: str, automation_id: str, allow: str) -> None:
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


async def test_a_button_hides_the_run_error_from_the_clicker(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#732: a run's error can tell what the automation does; the person who clicked sees
    only that it failed, not why. The details stay on the run for a manager's log."""
    from tests.test_automations import _test_actions

    services = app.state.services
    _test_actions(services.automations.registry)
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "E"})
    workspace_id = made.json()["id"]
    viewer = await make_account(workspace_id, "viewer")
    page_id = await attach_page(os.environ["TRAMEO_DATABASE_URL"], workspace_id)
    created = await client.post(
        f"/api/v1/workspaces/{workspace_id}/automations",
        headers=admin.headers,
        json={
            "name": "Writer",
            "trigger": {"type": "core.manual"},
            "steps": [
                {
                    "id": "w",
                    "type": "action",
                    "action": "test.write",
                    "config": {"page": str(page_id)},
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    await _write_button(services, str(page_id), created.json()["id"], "readers")
    url = f"/api/v1/pages/{page_id}/buttons/b1"
    clicked = await client.post(f"{url}/run", headers=viewer.headers)
    assert clicked.status_code == 202, clicked.text
    await services.automations.run_due()
    # The viewer, who cannot see the log, is told the run failed but not why.
    outcome = (
        await client.get(f"{url}/runs/{clicked.json()['id']}", headers=viewer.headers)
    ).json()
    assert (outcome["state"], outcome["error"]) == ("failed", None)
    # The reason is kept on the run itself, for a manager's log.
    stored = await services.automations.get_run(UUID(clicked.json()["id"]))
    assert stored.error == "The automation may not change this page."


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


async def test_who_chose_the_automation_of_a_button(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """A button runs the automation its author, or an owner of the workspace, chose for it;
    not one written in the page by someone else."""
    services = app.state.services
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "L"})
    workspace_id = made.json()["id"]
    member = await make_account(workspace_id, "editor")
    page_id = await attach_page(os.environ["TRAMEO_DATABASE_URL"], workspace_id)
    await services.automations.set_manager(UUID(workspace_id), UUID(member.user_id), True)

    async def automation(account: Account) -> str:
        created = await client.post(
            f"/api/v1/workspaces/{workspace_id}/automations",
            headers=account.headers,
            json={
                "name": "Ping",
                "trigger": {"type": "core.manual"},
                "steps": [
                    {
                        "id": "n",
                        "type": "action",
                        "action": "core.notify",
                        "config": {"to": ["trigger"], "title": "Hello"},
                    }
                ],
            },
        )
        assert created.status_code == 201, created.text
        return str(created.json()["id"])

    owners, members = await automation(admin), await automation(member)
    url = f"/api/v1/pages/{page_id}/buttons/b1"

    async def link(account: Account, automation_id: str) -> int:
        response = await client.put(
            f"{url}/automation", headers=account.headers, json={"automation_id": automation_id}
        )
        return response.status_code

    async def reason() -> Any:
        return (await client.get(url, headers=admin.headers)).json()["reason"]

    # Written in the page only: refused, whoever clicks.
    await _place_button(services, page_id, owners, "editors")
    assert await reason() == "not_linked"
    assert (await client.post(f"{url}/run", headers=admin.headers)).status_code == 403
    assert await link(member, owners) == 403
    assert await reason() == "not_linked"
    assert await link(admin, owners) == 204
    assert await reason() is None
    assert (await client.post(f"{url}/run", headers=member.headers)).status_code == 202

    # Their own: the member chooses it, until they may no longer manage it.
    await _place_button(services, page_id, members, "editors")
    assert await link(member, members) == 204
    assert await reason() is None
    assert (await client.get(url, headers=admin.headers)).json()["confirm"] is False
    # A copy of the button in another page still works, once the person confirms.
    copy = await attach_page(os.environ["TRAMEO_DATABASE_URL"], workspace_id)
    await _place_button(services, copy, members, "editors")
    copied = await client.get(f"/api/v1/pages/{copy}/buttons/b1", headers=admin.headers)
    assert (copied.json()["reason"], copied.json()["confirm"]) == (None, True)
    run_copy = f"/api/v1/pages/{copy}/buttons/b1/run"
    asked = await client.post(run_copy, headers=admin.headers)
    assert (asked.status_code, asked.json()["code"]) == (409, "button_unconfirmed")
    other = await client.post(run_copy, headers=admin.headers, params={"confirmed": owners})
    assert other.status_code == 409
    confirmed = await client.post(run_copy, headers=admin.headers, params={"confirmed": members})
    assert confirmed.status_code == 202, confirmed.text

    async def asks() -> bool:
        return bool((await client.get(url, headers=admin.headers)).json()["confirm"])

    # An earlier choice written back in the page is no longer at home there.
    await _place_button(services, page_id, owners, "editors")
    assert (await reason(), await asks()) == (None, True)
    await _place_button(services, page_id, members, "editors")
    assert (await reason(), await asks()) == (None, False)
    cleared = await client.put(
        f"{url}/automation", headers=member.headers, json={"automation_id": None}
    )
    assert cleared.status_code == 204
    assert (await reason(), await asks()) == (None, True)
    await services.automations.set_manager(UUID(workspace_id), UUID(member.user_id), False)
    assert await reason() == "not_linked"

    viewer = await make_account(workspace_id, "viewer")
    assert await link(viewer, owners) == 404


async def test_buttons_placed_before_are_listed_once(
    app: FastAPI, client: httpx.AsyncClient, alice: Account
) -> None:
    """They keep working until their automation is edited; one written later does not."""
    from sqlalchemy import text

    from trameo.api.v1.buttons import list_placed_buttons

    services = app.state.services
    page_id = await attach_page(os.environ["TRAMEO_DATABASE_URL"], alice.workspace_id)
    definition = {
        "name": "Ping",
        "trigger": {"type": "core.manual"},
        "steps": [
            {
                "id": "n",
                "type": "action",
                "action": "core.notify",
                "config": {"to": ["trigger"], "title": "Hello"},
            }
        ],
    }

    async def automation() -> str:
        created = await client.post(
            f"/api/v1/workspaces/{alice.workspace_id}/automations",
            headers=alice.headers,
            json=definition,
        )
        return str(created.json()["id"])

    async def reason(page: str) -> Any:
        url = f"/api/v1/pages/{page}/buttons/b1"
        return (await client.get(url, headers=alice.headers)).json()["reason"]

    old, new = await automation(), await automation()
    await _place_button(services, page_id, old, "editors")
    async with services.engine.begin() as conn:
        await conn.execute(text("DELETE FROM automation_cursor WHERE name = 'buttons'"))
    assert await reason(page_id) == "not_linked"
    await list_placed_buttons(services)
    assert await reason(page_id) is None
    first = await client.get(f"/api/v1/pages/{page_id}/buttons/b1", headers=alice.headers)
    assert first.json()["confirm"] is False

    later = await attach_page(os.environ["TRAMEO_DATABASE_URL"], alice.workspace_id)
    await _place_button(services, later, new, "editors")
    await list_placed_buttons(services)
    assert await reason(later) == "not_linked"

    # A pause is not an edit.
    await client.post(f"/api/v1/automations/{old}/pause", headers=alice.headers)
    await client.post(f"/api/v1/automations/{old}/resume", headers=alice.headers)
    assert await reason(page_id) is None
    edited = await client.put(f"/api/v1/automations/{old}", headers=alice.headers, json=definition)
    assert edited.status_code == 200, edited.text
    assert await reason(page_id) == "not_linked"


def test_no_page_keeps_the_instance_from_starting() -> None:
    """What devices wrote in a button may be of any type."""
    from trameo.api.v1.buttons import _placed_in

    known, other = str(uuid4()), str(uuid4())
    doc: Doc[Any] = Doc()
    content = doc.get("content", type=XmlFragment)
    for automation, block in (
        ([known], "b1"),
        ({"id": known}, "b2"),
        (known, "b\x003"),
        (known, ["b4"]),
        (known, "x" * 65),
        (other, "b5"),
        (known, "b6"),
    ):
        content.children.append(
            XmlElement("automationButton", {"automation": automation, "blockId": block})
        )
    assert _placed_in(doc, {known}) == {(UUID(known), "b6")}
