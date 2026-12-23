"""Runs made on a device without a network (#246): the definition a device keeps, a run
sent at the reconnection, continued here from where the device stopped, never twice."""

import os
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI

from tests.conftest import Account, MakeAccount, attach_page
from tests.test_buttons import _write_button

pytestmark = pytest.mark.db

# A page created on the device, not yet known to the server.
NEW_PAGE = str(uuid4())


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
        "variables": {"steps": {"create": {"page_id": NEW_PAGE}}},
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
    assert f"Ready: {NEW_PAGE}" in await _titles(client, editor)

    # Sent again (a retry after a lost answer): the same run, not executed twice.
    again = await client.post(f"{ctx['url']}/device-runs", headers=editor.headers, json=body)
    assert again.status_code == 201
    assert again.json()["id"] == sent.json()["id"]
    await services.automations.run_due()
    assert (await _titles(client, editor)).count(f"Ready: {NEW_PAGE}") == 1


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


async def test_a_forged_cursor_is_not_continued(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#359: the server walks the definition again and continues only where the device
    must have stopped; outputs of steps the device did not run are not taken."""
    ctx = await _setup(app, client, admin, make_account)
    editor = ctx["editor"]
    services = app.state.services
    definition = (await client.get(ctx["url"], headers=editor.headers)).json()["definition"]
    path = f"{ctx['url']}/device-runs"

    # Straight to the server's step, without the output of the device's step.
    skipped = await client.post(
        path,
        headers=editor.headers,
        json=_run(definition["updated_at"], variables={"steps": {}}),
    )
    assert (skipped.json()["state"], skipped.json()["reason"]) == ("refused", "device_cursor")

    # A cursor past the end, or malformed.
    for cursor in ([{"path": [], "i": 2, "attempts": 0}], [{"path": "x", "i": 1}]):
        sent = await client.post(
            path, headers=editor.headers, json=_run(definition["updated_at"], cursor=cursor)
        )
        assert sent.json()["reason"] == "device_cursor", cursor
    malformed = await client.post(
        path, headers=editor.headers, json=_run(definition["updated_at"], cursor=["x"])
    )
    assert malformed.status_code == 422

    # The output of the server's own step, sent by the device, is dropped.
    forged = await client.post(
        path,
        headers=editor.headers,
        json=_run(
            definition["updated_at"],
            variables={
                "steps": {
                    "create": {"page_id": NEW_PAGE, "extra": "dropped"},
                    "tell": {"forged": True},
                }
            },
        ),
    )
    assert forged.json()["state"] == "queued"
    from sqlalchemy import select

    from trameo.automations.models import AutomationRun

    async with services.automations._engine.connect() as conn:
        kept = (
            await conn.execute(
                select(AutomationRun.variables).where(AutomationRun.id == forged.json()["id"])
            )
        ).scalar_one()
    assert kept["steps"] == {"create": {"page_id": NEW_PAGE}}
    assert kept["device_steps"] == ["create"]


async def test_a_condition_is_evaluated_again(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#359: a branch the device claims is checked with the server's own evaluation."""
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "If"})
    workspace_id = made.json()["id"]
    editor = await make_account(workspace_id, "editor")
    page_id = await attach_page(os.environ["TRAMEO_DATABASE_URL"], workspace_id)
    created = await client.post(
        f"/api/v1/workspaces/{workspace_id}/automations",
        headers=admin.headers,
        json={
            "name": "Approve",
            "trigger": {"type": "core.manual"},
            "offline_mode": "partial",
            "steps": [
                {
                    "id": "check",
                    "type": "if",
                    "condition": {
                        "type": "core.compare",
                        "config": {"left": "draft", "operator": "equals", "right": "approved"},
                    },
                    "then": [
                        {
                            "id": "tell",
                            "type": "action",
                            "action": "core.notify",
                            "config": {"to": ["trigger"], "title": "Approved"},
                        }
                    ],
                    "else": [],
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    await _write_button(app.state.services, page_id, created.json()["id"], "editors")
    url = f"/api/v1/pages/{page_id}/buttons/b1"
    definition = (await client.get(url, headers=editor.headers)).json()["definition"]

    claimed = await client.post(
        f"{url}/device-runs",
        headers=editor.headers,
        json=_run(
            definition["updated_at"],
            log=[{"step": "check", "type": "if", "result": True}],
            cursor=[
                {"path": [], "i": 1, "attempts": 0},
                {"path": [0, "then"], "i": 0, "attempts": 0},
            ],
            variables={"steps": {}},
        ),
    )
    assert (claimed.json()["state"], claimed.json()["reason"]) == ("refused", "device_cursor")
    await app.state.services.automations.run_due()
    assert "Approved" not in await _titles(client, editor)


def test_device_values_never_reach_guarded_settings() -> None:
    """#359: a webhook's URL and headers are resolved without the device's outputs."""
    from trameo.automations.service import _without_device_values
    from trameo.automations.variables import resolve
    from trameo.automations.webhook import webhook_action
    from trameo.core.network import AddressPolicy

    action = webhook_action(AddressPolicy.restricted([]))
    guarded = {s.name for s in action.settings if not s.device_values}
    assert guarded == {"url", "headers"}
    variables = {
        "trigger": {"via": "button"},
        "steps": {"create": {"page_id": "evil.example"}, "server": {"id": "ok"}},
        "device_steps": ["create"],
    }
    trusted = _without_device_values(variables)
    now = datetime.now(UTC)
    assert resolve("https://{{steps.create.page_id}}/x", trusted, now) == (
        "https://{{steps.create.page_id}}/x"
    )
    assert resolve("{{steps.server.id}}", trusted, now) == "ok"
    assert resolve("{{steps.create.page_id}}", variables, now) == "evil.example"


async def test_a_created_page_must_be_new_or_made_by_the_person(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#374: the page a device says it created is new, or was created by the person who
    clicked, in the automation's workspace; otherwise the run is not continued."""
    from pycrdt import Doc

    from trameo.workspaces import root_doc_id

    ctx = await _setup(app, client, admin, make_account)
    editor = ctx["editor"]
    workspace_id = ctx["automation"]["workspace_id"]
    definition = (await client.get(ctx["url"], headers=editor.headers)).json()["definition"]
    path = f"{ctx['url']}/device-runs"
    store = app.state.services.store
    database = os.environ["TRAMEO_DATABASE_URL"]

    async def created(author: Account | None) -> str:
        page_id = await attach_page(database, workspace_id)
        if author is not None:
            await store.append(
                root_doc_id(UUID(workspace_id)),
                # A valid update that changes nothing: the root is read again by others.
                Doc().get_update(),
                UUID(author.user_id),
                changes={"created": {page_id: {"kind": "page"}}},
            )
        return page_id

    async def sent(page_id: str) -> dict[str, Any]:
        response = await client.post(
            path,
            headers=editor.headers,
            json=_run(
                definition["updated_at"],
                variables={"steps": {"create": {"page_id": page_id}}},
            ),
        )
        assert response.status_code == 201, response.text
        return dict(response.json())

    mine = await sent(await created(editor))
    assert mine["state"] == "queued"
    for page_id in (await created(ctx["admin"]), await created(None), "not-a-page"):
        refused = await sent(page_id)
        assert (refused["state"], refused["reason"]) == ("refused", "device_cursor"), page_id
    other = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "B"})
    elsewhere = await attach_page(database, other.json()["id"])
    assert (await sent(elsewhere))["reason"] == "device_cursor"


async def test_a_run_cannot_start_before_its_definition(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#375: a device cannot have run a definition before it existed; a clock a few
    minutes late is allowed, and the run is then dated from the definition."""
    ctx = await _setup(app, client, admin, make_account)
    editor = ctx["editor"]
    definition = (await client.get(ctx["url"], headers=editor.headers)).json()["definition"]
    path = f"{ctx['url']}/device-runs"
    changed_at = datetime.fromisoformat(definition["updated_at"])

    long_before = await client.post(
        path,
        headers=editor.headers,
        json=_run(
            definition["updated_at"],
            started_at=(changed_at - timedelta(days=30)).isoformat(),
        ),
    )
    assert (long_before.json()["state"], long_before.json()["reason"]) == (
        "refused",
        "device_time",
    )

    late_clock = await client.post(
        path,
        headers=editor.headers,
        json=_run(
            definition["updated_at"],
            started_at=(changed_at - timedelta(minutes=2)).isoformat(),
        ),
    )
    assert late_clock.json()["state"] == "queued"
    run = await app.state.services.automations.get_run(late_clock.json()["id"])
    assert run.created_at == changed_at

    future = await client.post(
        path,
        headers=editor.headers,
        json=_run(
            definition["updated_at"], started_at=(datetime.now(UTC) + timedelta(days=1)).isoformat()
        ),
    )
    recorded = await app.state.services.automations.get_run(future.json()["id"])
    assert recorded.created_at <= datetime.now(UTC)


async def test_a_run_not_taken_keeps_no_definition(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#751: a run a device sends that is not taken (here stopped because the automation
    changed) keeps neither the definition it would have run nor the device's log."""
    from sqlalchemy import select

    from trameo.automations.models import AutomationRun

    ctx = await _setup(app, client, admin, make_account)
    editor, url = ctx["editor"], ctx["url"]
    services = app.state.services.automations
    stopped = await client.post(
        f"{url}/device-runs",
        headers=editor.headers,
        json=_run("2000-01-01T00:00:00+00:00"),
    )
    assert stopped.status_code == 201, stopped.text
    assert (stopped.json()["state"], stopped.json()["reason"]) == ("stopped", "changed")
    async with services._engine.connect() as conn:
        row = (
            await conn.execute(
                select(AutomationRun.definition, AutomationRun.log).where(
                    AutomationRun.id == UUID(stopped.json()["id"])
                )
            )
        ).one()
    assert (row.definition, row.log) == ([], [])


async def test_a_finished_run_is_not_dated_before_the_automation_existed(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#745: a run the device finished carries dates chosen on the device and is never
    continued, so neither date is checked; it still cannot be dated before the automation
    was created, whatever the device claims."""
    ctx = await _setup(app, client, admin, make_account)
    editor, url = ctx["editor"], ctx["url"]
    automation = await app.state.services.automations.get(UUID(ctx["automation"]["id"]))
    long_ago = (automation.created_at - timedelta(days=365)).isoformat()
    sent = await client.post(
        f"{url}/device-runs",
        headers=editor.headers,
        json=_run(long_ago, finished=True, cursor=[], started_at=long_ago),
    )
    assert sent.status_code == 201, sent.text
    run = await app.state.services.automations.get_run(UUID(sent.json()["id"]))
    assert run.state in ("succeeded", "failed")
    assert run.created_at >= automation.created_at


async def test_a_device_name_is_kept_to_one_plain_line(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#750: the device name is shown in the run log, so it is kept to one plain line,
    without control characters or extra whitespace, before it is stored."""
    ctx = await _setup(app, client, admin, make_account)
    editor, url = ctx["editor"], ctx["url"]
    definition = (await client.get(url, headers=editor.headers)).json()["definition"]
    sent = await client.post(
        f"{url}/device-runs",
        headers=editor.headers,
        json=_run(
            definition["updated_at"], finished=True, cursor=[], device="  Lap\ntop\x00\t 2  "
        ),
    )
    assert sent.status_code == 201, sent.text
    run = await app.state.services.automations.get_run(UUID(sent.json()["id"]))
    assert run.device == "Lap top 2"


async def test_device_runs_are_checked_and_counted(
    app: FastAPI,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A device's word never suspends an automation (#730), and its runs count toward the
    limits from when they reach the server, however long ago they started (#731)."""
    from dataclasses import replace

    services = app.state.services.automations
    ctx = await _setup(app, client, admin, make_account)
    editor, url = ctx["editor"], ctx["url"]
    definition = (await client.get(url, headers=editor.headers)).json()["definition"]
    for _ in range(services.limits.failures_to_suspend + 1):
        sent = await client.post(
            f"{url}/device-runs",
            headers=editor.headers,
            json=_run(definition["updated_at"], finished=True, failed=True, cursor=[]),
        )
        assert sent.status_code == 201, sent.text
    automation = await services.get(UUID(ctx["automation"]["id"]))
    assert (automation.state, automation.consecutive_failures) == ("active", 0)

    # Two days later, runs started when the definition was made: counted all the same.
    later = datetime.now(UTC) + timedelta(days=2)
    monkeypatch.setattr(services, "now", lambda: later)
    monkeypatch.setattr(services, "limits", replace(services.limits, per_day=2, per_minute=10))
    states = []
    for _ in range(4):
        sent = await client.post(
            f"{url}/device-runs",
            headers=editor.headers,
            json=_run(definition["updated_at"], started_at=definition["updated_at"]),
        )
        states.append(sent.json()["state"])
    assert states.count("queued") <= 2
    assert "refused" in states


async def test_an_online_automation_takes_no_device_run(
    app: FastAPI, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """Its button gives no definition: no run comes from a device (#730)."""
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "On"})
    workspace_id = made.json()["id"]
    editor = await make_account(workspace_id, "editor")
    page_id = await attach_page(os.environ["TRAMEO_DATABASE_URL"], workspace_id)
    created = await client.post(
        f"/api/v1/workspaces/{workspace_id}/automations",
        headers=admin.headers,
        json={
            "name": "Tell",
            "trigger": {"type": "core.manual"},
            "steps": [
                {
                    "id": "tell",
                    "type": "action",
                    "action": "core.notify",
                    "config": {"to": ["trigger"], "title": "Hi"},
                }
            ],
        },
    )
    await _write_button(app.state.services, page_id, created.json()["id"], "editors")
    sent = await client.post(
        f"/api/v1/pages/{page_id}/buttons/b1/device-runs",
        headers=editor.headers,
        json=_run(datetime.now(UTC).isoformat(), finished=True, failed=True, cursor=[]),
    )
    assert sent.status_code == 403
    assert sent.json()["params"]["reason"] == "online_only"


async def test_runs_of_an_old_definition_keep_no_log_but_count(
    app: FastAPI,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Runs sent for a definition changed since are stopped and keep no log (#743), but they
    ran their steps on the device, so they still count toward the automation's rate (#748)."""
    from dataclasses import replace

    services = app.state.services.automations
    monkeypatch.setattr(services, "limits", replace(services.limits, per_minute=2))
    ctx = await _setup(app, client, admin, make_account)
    editor, url = ctx["editor"], ctx["url"]
    old = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    for _ in range(2):
        sent = await client.post(
            f"{url}/device-runs",
            headers=editor.headers,
            json=_run(old, log=[{"step": "x", "result": "ok"}] * 50),
        )
        assert (sent.json()["state"], sent.json()["reason"]) == ("stopped", "changed")
    run = await services.get_run(sent.json()["id"])
    assert run.log == []
    # The two runs reached the server, so that member's next click is over the per-minute
    # rate, which is counted against their own clicks (#744).
    clicked = await client.post(f"{url}/run", headers=editor.headers, json={})
    assert clicked.status_code in (200, 201, 202), clicked.text
    assert (clicked.json()["state"], clicked.json()["reason"]) == ("refused", "per_minute")
