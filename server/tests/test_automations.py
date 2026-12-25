"""Automations (ADR 0044): definitions and their checks, runs with branches and error
handlers, retries, guards (loops, rate, failures, time, holds), rights, history
attribution, secrets, and the API."""

import asyncio
import os
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from pycrdt import Doc, Text
from sqlalchemy import text

from tests.conftest import Account, MakeAccount, attach_page
from trameo.automations import (
    Action,
    AutomationService,
    Context,
    DefinitionError,
    Draft,
    Limits,
    Refused,
    Setting,
    StepError,
    compare,
    core_registry,
)
from trameo.automations.variables import resolve
from trameo.core.actor import Acting
from trameo.core.crypto import KeyBox

pytestmark = pytest.mark.db

# --- Pure parts ------------------------------------------------------------------------


def test_compare() -> None:
    assert compare("a", "equals", "a")
    assert compare(3, "equals", "3.0")
    assert compare("a", "differs", "b")
    assert compare("Lisbon trip", "contains", "lisbon")
    assert compare(["x", "y"], "contains", "y")
    assert compare("", "empty", None)
    assert compare([1], "not_empty", None)
    assert compare("10", "greater", 9)
    assert compare("2026-12-01", "less", "2026-12-10")
    assert not compare(None, "greater", 1)


def test_variables() -> None:
    now = datetime(2026, 12, 10, 9, 5, tzinfo=UTC)
    variables = {"trigger": {"n": 3, "page": {"title": "Notes"}}, "steps": {"a": {"x": [1, 2]}}}
    assert resolve("{{trigger.n}}", variables, now) == 3
    assert resolve("{{ steps.a.x }}", variables, now) == [1, 2]
    assert resolve("“{{trigger.page.title}}” on {{date}} at {{time}}", variables, now) == (
        "“Notes” on 2026-12-10 at 09:05"
    )
    assert resolve("{{unknown.path}} stays", variables, now) == "{{unknown.path}} stays"
    assert resolve({"to": ["{{trigger.n}}"]}, variables, now) == {"to": [3]}


def _notify(step_id: str, title: str = "Hi") -> dict[str, Any]:
    return {
        "id": step_id,
        "type": "action",
        "action": "core.notify",
        "config": {"to": ["author"], "title": title},
    }


def test_definition_checks() -> None:
    registry = core_registry()
    registry.check_trigger({"type": "core.manual"})
    with pytest.raises(DefinitionError, match="unknown trigger"):
        registry.check_trigger({"type": "nope"})
    registry.check_steps(
        [
            {
                "id": "if",
                "type": "if",
                "condition": {
                    "all": [
                        {
                            "type": "core.compare",
                            "config": {"left": "{{trigger.n}}", "operator": "greater", "right": 1},
                        },
                        {"not": {"type": "core.compare", "config": {"operator": "empty"}}},
                    ]
                },
                "then": [_notify("a")],
                "else": [],
            }
        ]
    )
    with pytest.raises(DefinitionError, match="used twice"):
        registry.check_steps([_notify("a"), _notify("a")])
    with pytest.raises(DefinitionError, match="unknown action"):
        registry.check_steps([{"id": "x", "type": "action", "action": "nope"}])
    with pytest.raises(DefinitionError, match="required"):
        registry.check_steps(
            [{"id": "x", "type": "action", "action": "core.notify", "config": {"to": ["author"]}}]
        )
    with pytest.raises(DefinitionError, match="unknown setting"):
        registry.check_steps([{**_notify("x"), "config": {"to": ["author"], "title": "t", "z": 1}}])
    with pytest.raises(DefinitionError, match="expected choice"):
        registry.check_steps(
            [
                {
                    "id": "x",
                    "type": "if",
                    "condition": {"type": "core.compare", "config": {"operator": "like"}},
                }
            ]
        )
    nested: list[Any] = []
    inner = nested
    for depth in range(12):
        step = {
            "id": f"s{depth}",
            "type": "if",
            "condition": {"type": "core.compare", "config": {"operator": "empty"}},
            "then": [],
            "else": [],
        }
        inner.append(step)
        inner = step["then"]
    with pytest.raises(DefinitionError, match="nested"):
        registry.check_steps(nested)


# --- Engine ----------------------------------------------------------------------------


@dataclass
class Clock:
    now: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __call__(self) -> datetime:
        return self.now


@dataclass
class Probe:
    """What the test actions saw."""

    flaky_left: int = 0
    calls: list[str] = field(default_factory=list)
    secret: str | None = None


PROBE = Probe()


async def _flaky(context: Context, config: dict[str, Any]) -> dict[str, Any]:
    PROBE.calls.append("flaky")
    if PROBE.flaky_left > 0:
        PROBE.flaky_left -= 1
        raise StepError("busy", temporary=True)
    return {"ok": True}


async def _fail(context: Context, config: dict[str, Any]) -> None:
    PROBE.calls.append("fail")
    raise StepError(str(config.get("message") or "broken"))


async def _slow(context: Context, config: dict[str, Any]) -> None:
    await asyncio.sleep(1)


async def _secret(context: Context, config: dict[str, Any]) -> dict[str, Any]:
    PROBE.secret = str(config.get("token"))
    return {"length": len(PROBE.secret)}


async def _write(context: Context, config: dict[str, Any]) -> dict[str, Any]:
    page_id = UUID(str(config["page"]))
    await context.require_page(page_id, "write")
    doc: Doc[Any] = Doc()
    doc["note"] = note = Text()
    note += "written by an automation"
    await context.write(str(page_id), doc.get_update())
    return {"page": str(page_id)}


def _test_actions(registry: Any) -> None:
    for action in (
        Action("test.flaky", "Flaky", run=_flaky),
        Action("test.fail", "Fail", settings=(Setting("message"),), run=_fail),
        Action("test.slow", "Slow", run=_slow),
        Action("test.secret", "Secret", settings=(Setting("token", secret=True),), run=_secret),
        Action(
            "test.write", "Write", settings=(Setting("page", "page", required=True),), run=_write
        ),
    ):
        if action.id not in registry.actions:
            registry.add_action(action)


@pytest.fixture
def services(app: FastAPI) -> Any:
    services = app.state.services
    _test_actions(services.automations.registry)
    return services


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def engine_of(services: Any, clock: Clock) -> Any:
    """A service of its own (clock, limits, key), sharing the app's rights and hub."""

    def make(**limits: Any) -> AutomationService:
        app_service = services.automations
        return AutomationService(
            services.engine,
            app_service.registry,
            app_service.rights,
            notifier=services.notifications,
            writer=app_service.writer,
            box=KeyBox(os.urandom(32)),
            limits=Limits(**{"retries": (10, 60, 300), **limits}),
            clock=clock,
        )

    PROBE.calls.clear()
    PROBE.flaky_left = 0
    return make


async def _notifications(client: httpx.AsyncClient, account: Account) -> list[dict[str, Any]]:
    response = await client.get("/api/v1/notifications", headers=account.headers)
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


def _manual(steps: list[Any], name: str = "Test") -> Draft:
    return Draft(name=name, trigger={"type": "core.manual"}, steps=steps)


async def test_a_long_answer_of_a_local_model_stays_marked(
    engine_of: Any, services: Any, make_account: MakeAccount
) -> None:
    """The mark that keeps online models away outlives outputs cut at their limit."""
    owner = await make_account()
    seen: list[dict[str, Any]] = []

    async def local(context: Any, config: dict[str, Any]) -> dict[str, Any]:
        return {"text": "x" * 2_500_000, "local_only": True}

    async def look(context: Any, config: dict[str, Any]) -> None:
        seen.append(context.variables["steps"])

    registry = services.automations.registry
    for action in (Action("test.local", "Local", run=local), Action("test.look", "Look", run=look)):
        registry.actions.pop(action.id, None)
        registry.add_action(action)
    names = {"first": "test.local", "second": "test.local", "third": "test.look"}
    steps = [{"id": i, "type": "action", "action": a, "config": {}} for i, a in names.items()]
    service: AutomationService = engine_of()
    automation = await service.create(UUID(owner.workspace_id), UUID(owner.user_id), _manual(steps))
    await service.start(automation.id, {}, triggered_by=UUID(owner.user_id))
    await service.run_due()
    assert [seen[0][step]["local_only"] for step in ("first", "second")] == [True, True]
    assert len(seen[0]["first"]["text"]) < 2_500_000


async def test_branches_and_error_handler(
    engine_of: Any, client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    owner = await make_account()
    service: AutomationService = engine_of()
    steps = [
        {
            "id": "big",
            "type": "if",
            "condition": {
                "type": "core.compare",
                "config": {"left": "{{trigger.n}}", "operator": "greater", "right": 5},
            },
            "then": [_notify("say-big", "Big {{trigger.n}}")],
            "else": [
                {
                    "id": "try",
                    "type": "action",
                    "action": "test.fail",
                    "config": {"message": "nope {{trigger.n}}"},
                    "catch": [_notify("say-error", "Caught: {{error.message}}")],
                },
                _notify("after", "After"),
            ],
        }
    ]
    automation = await service.create(UUID(owner.workspace_id), UUID(owner.user_id), _manual(steps))

    run = await service.start(automation.id, {"n": 10}, triggered_by=UUID(owner.user_id))
    assert run.state == "queued"
    assert await service.run_due() == 1
    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert [(e["step"], e["result"]) for e in done.log] == [("big", True), ("say-big", "ok")]

    run = await service.start(automation.id, {"n": 1}, triggered_by=UUID(owner.user_id))
    await service.run_due()
    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert [(e["step"], e["result"]) for e in done.log] == [
        ("big", False),
        ("try", "error"),
        ("say-error", "ok"),
        ("after", "ok"),
    ]
    assert done.log[1]["error"] == "nope 1"
    titles = [n["title"] for n in await _notifications(client, owner)]
    assert "Big 10" in titles
    assert "Caught: nope 1" in titles
    assert "After" in titles


async def test_failures_notify_then_suspend(
    engine_of: Any, client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    owner = await make_account()
    service: AutomationService = engine_of(failures_to_suspend=2)
    automation = await service.create(
        UUID(owner.workspace_id),
        UUID(owner.user_id),
        _manual([{"id": "f", "type": "action", "action": "test.fail"}, _notify("never")]),
    )
    for _ in range(2):
        await service.start(automation.id, {}, triggered_by=UUID(owner.user_id))
        await service.run_due()
    runs = await service.runs(automation.id)
    assert [r.state for r in runs] == ["failed", "failed"]
    assert all(len(r.log) == 1 for r in runs)
    current = await service.get(automation.id)
    assert (current.state, current.suspended_reason) == ("suspended", "failures")
    events = {n["event_type"] for n in await _notifications(client, owner)}
    assert {"automations.failed", "automations.suspended"} <= events

    refused = await service.start(automation.id, {}, triggered_by=UUID(owner.user_id))
    assert (refused.state, refused.reason) == ("refused", "suspended")
    resumed = await service.resume(automation.id)
    assert (resumed.state, resumed.consecutive_failures) == ("active", 0)


async def test_retries_wait_then_succeed(
    engine_of: Any, clock: Clock, make_account: MakeAccount
) -> None:
    owner = await make_account()
    service: AutomationService = engine_of()
    automation = await service.create(
        UUID(owner.workspace_id),
        UUID(owner.user_id),
        _manual([{"id": "f", "type": "action", "action": "test.flaky"}]),
    )
    PROBE.flaky_left = 2
    run = await service.start(automation.id, {}, triggered_by=UUID(owner.user_id))
    await service.run_due()
    waiting = await service.get_run(run.id)
    assert waiting.state == "waiting"
    assert waiting.due_at == clock.now + timedelta(seconds=10)
    # Not due yet.
    assert await service.run_due() == 0
    clock.now += timedelta(seconds=10)
    await service.run_due()
    assert (await service.get_run(run.id)).state == "waiting"
    clock.now += timedelta(seconds=60)
    await service.run_due()
    done = await service.get_run(run.id)
    assert done.state == "succeeded"
    assert [e["attempt"] for e in done.log] == [1, 2, 3]
    assert PROBE.calls == ["flaky", "flaky", "flaky"]


async def test_retries_run_out(engine_of: Any, clock: Clock, make_account: MakeAccount) -> None:
    owner = await make_account()
    service: AutomationService = engine_of(retries=(1,))
    automation = await service.create(
        UUID(owner.workspace_id),
        UUID(owner.user_id),
        _manual([{"id": "f", "type": "action", "action": "test.flaky"}]),
    )
    PROBE.flaky_left = 5
    run = await service.start(automation.id, {}, triggered_by=UUID(owner.user_id))
    await service.run_due()
    clock.now += timedelta(seconds=1)
    await service.run_due()
    done = await service.get_run(run.id)
    assert (done.state, done.error) == ("failed", "busy")


async def test_time_limit(engine_of: Any, make_account: MakeAccount) -> None:
    owner = await make_account()
    service: AutomationService = engine_of(max_seconds=0.05)
    automation = await service.create(
        UUID(owner.workspace_id),
        UUID(owner.user_id),
        _manual([{"id": "s", "type": "action", "action": "test.slow"}]),
    )
    run = await service.start(automation.id, {}, triggered_by=UUID(owner.user_id))
    await service.run_due()
    done = await service.get_run(run.id)
    assert (done.state, done.reason) == ("stopped", "time")


async def test_rate_and_loops(engine_of: Any, make_account: MakeAccount) -> None:
    owner = await make_account()
    service: AutomationService = engine_of(per_minute=2, refused_to_suspend=2, max_depth=2)
    automation = await service.create(
        UUID(owner.workspace_id), UUID(owner.user_id), _manual([_notify("n")])
    )
    me = UUID(owner.user_id)
    assert (await service.start(automation.id, triggered_by=me)).state == "queued"
    assert (await service.start(automation.id, triggered_by=me)).state == "queued"
    third = await service.start(automation.id, triggered_by=me)
    assert (third.state, third.reason) == ("refused", "per_minute")
    assert (await service.get(automation.id)).state == "active"
    await service.start(automation.id, triggered_by=me)
    assert (await service.get(automation.id)).suspended_reason == "rate"
    await service.resume(automation.id)

    other = await service.create(
        UUID(owner.workspace_id), UUID(owner.user_id), _manual([_notify("n")])
    )
    with pytest.raises(Refused):
        await service.start(
            other.id, triggered_by=me, source=Acting(me, other.id, UUID(int=1), depth=0)
        )
    deep = await service.start(
        other.id, triggered_by=me, source=Acting(me, automation.id, UUID(int=1), depth=2)
    )
    assert (deep.state, deep.reason, deep.depth) == ("stopped", "depth", 3)
    fine = await service.start(
        other.id, triggered_by=me, source=Acting(me, automation.id, UUID(int=1), depth=1)
    )
    assert (fine.state, fine.depth) == ("queued", 2)


async def test_a_device_run_that_ran_its_steps_counts_toward_the_rate(
    engine_of: Any, make_account: MakeAccount
) -> None:
    """A device run the server will not continue because the definition changed since still
    ran its steps on the device, so it counts toward the rate like any other run (#748)."""
    owner = await make_account()
    service: AutomationService = engine_of(per_minute=1)
    automation = await service.create(
        UUID(owner.workspace_id), UUID(owner.user_id), _manual([_notify("n")])
    )
    me = UUID(owner.user_id)
    stale = service.now() - timedelta(hours=1)
    run, _recorded = await service.record_device_run(
        automation.id,
        UUID(int=0x748),
        {"via": "button"},
        me,
        device="Laptop",
        started_at=stale,
        definition_at=stale,
        finished=False,
        failed=False,
        log=[{"step": "n", "type": "action", "result": "ok", "action": "core.notify"}],
        cursor=[{"path": [], "i": 1, "attempts": 0}],
        variables={"steps": {}},
    )
    assert (run.state, run.reason) == ("stopped", "changed")
    # It ran on the device, so that member's next click is over the per-minute rate (#744).
    nxt = await service.start(automation.id, {"via": "button"}, triggered_by=me, personal_only=True)
    assert (nxt.state, nxt.reason) == ("refused", "per_minute")


async def test_simultaneous_runs_cannot_pass_the_same_rate(
    engine_of: Any, make_account: MakeAccount
) -> None:
    """Runs started at the same moment are counted one at a time, so they cannot each slip
    under the automation's rate before the others are recorded (#749)."""
    owner = await make_account()
    service: AutomationService = engine_of(per_minute=1)
    automation = await service.create(
        UUID(owner.workspace_id), UUID(owner.user_id), _manual([_notify("n")])
    )
    me = UUID(owner.user_id)
    runs = await asyncio.gather(*(service.start(automation.id, triggered_by=me) for _ in range(4)))
    assert sorted(r.state for r in runs) == ["queued", "refused", "refused", "refused"]
    assert all(r.reason == "per_minute" for r in runs if r.state == "refused")


async def test_one_members_clicks_do_not_stop_a_button_for_everyone(
    engine_of: Any, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """A button's clicks are rate-limited against the clicking member's own clicks, so one
    member clicking past the rate is refused but the automation stays active and another
    member can still click it (#744)."""
    made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Clicks"})
    workspace_id = made.json()["id"]
    first = await make_account(workspace_id, "editor")
    second = await make_account(workspace_id, "editor")
    service: AutomationService = engine_of(per_minute=1, refused_to_suspend=2)
    automation = await service.create(
        UUID(workspace_id), UUID(admin.user_id), _manual([_notify("n")])
    )

    async def click(who: Account) -> Any:
        return await service.start(
            automation.id, {"via": "button"}, triggered_by=UUID(who.user_id), personal_only=True
        )

    assert (await click(first)).state == "queued"
    for _ in range(3):
        refused = await click(first)
        assert (refused.state, refused.reason) == ("refused", "per_minute")
    # One member's clicks neither suspend the automation nor refuse another member's click.
    assert (await service.get(automation.id)).state == "active"
    assert (await click(second)).state == "queued"


async def test_holds(
    engine_of: Any, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    owner = await make_account()
    service: AutomationService = engine_of()
    automation = await service.create(
        UUID(owner.workspace_id), UUID(owner.user_id), _manual([_notify("n")])
    )
    forbidden = await client.put(
        "/api/v1/admin/automations/holds",
        headers=owner.headers,
        json={"workspace_id": owner.workspace_id, "held": True},
    )
    assert forbidden.status_code == 403
    held = await client.put(
        "/api/v1/admin/automations/holds",
        headers=admin.headers,
        json={"workspace_id": owner.workspace_id, "held": True},
    )
    assert held.status_code == 200, held.text
    assert owner.workspace_id in held.json()["workspaces"]
    run = await service.start(automation.id, triggered_by=UUID(owner.user_id))
    assert (run.state, run.reason) == ("refused", "held")
    released = await client.put(
        "/api/v1/admin/automations/holds",
        headers=admin.headers,
        json={"workspace_id": owner.workspace_id, "held": False},
    )
    assert owner.workspace_id not in released.json()["workspaces"]
    assert (await service.start(automation.id, triggered_by=UUID(owner.user_id))).state == "queued"


async def test_secrets(engine_of: Any, make_account: MakeAccount, migrated: str) -> None:
    owner = await make_account()
    service: AutomationService = engine_of()
    step = {"id": "s", "type": "action", "action": "test.secret", "config": {"token": "s3cr3t"}}
    automation = await service.create(
        UUID(owner.workspace_id), UUID(owner.user_id), _manual([step])
    )
    stored = automation.steps[0]["config"]["token"]
    assert isinstance(stored, dict)
    assert "sealed" in stored
    assert "s3cr3t" not in str(automation.steps)
    # Saved again with {"secret": true}: the stored secret stays.
    kept = {**step, "config": {"token": {"secret": True}}}
    updated = await service.update(automation.id, _manual([kept]), automation.author_id)
    assert updated.steps[0]["config"]["token"] == stored
    run = await service.start(automation.id, triggered_by=UUID(owner.user_id))
    await service.run_due()
    assert PROBE.secret == "s3cr3t"  # noqa: S105 - test value
    assert (await service.get_run(run.id)).state == "succeeded"
    with pytest.raises(DefinitionError):
        await service.update(
            automation.id, _manual([{**kept, "id": "other"}]), automation.author_id
        )


async def test_attribution_and_rights(
    engine_of: Any,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
    migrated: str,
) -> None:
    shared = await client.post(
        "/api/v1/workspaces", headers=admin.headers, json={"name": "Automations"}
    )
    workspace_id = shared.json()["id"]
    viewer = await make_account(workspace_id, "viewer")
    page = await attach_page(migrated, workspace_id)
    service: AutomationService = engine_of()
    automation = await service.create(
        UUID(workspace_id),
        UUID(admin.user_id),
        Draft(
            name="Writer",
            trigger={"type": "core.manual"},
            steps=[{"id": "w", "type": "action", "action": "test.write", "config": {"page": page}}],
        ),
    )
    # A viewer behind the run: it acts with their rights, and may not write.
    refused = await service.start(automation.id, triggered_by=UUID(viewer.user_id))
    await service.run_due()
    done = await service.get_run(refused.id)
    assert done.state == "failed"
    assert done.error == "The automation may not change this page."

    run = await service.start(automation.id, triggered_by=UUID(admin.user_id))
    await service.run_due()
    assert (await service.get_run(run.id)).state == "succeeded"
    from sqlalchemy.ext.asyncio import create_async_engine

    db = create_async_engine(migrated)
    async with db.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT author_id, automation_id FROM doc_updates WHERE doc_id = :d "
                    "ORDER BY id DESC LIMIT 1"
                ),
                {"d": page},
            )
        ).one()
    await db.dispose()
    assert (str(row.author_id), row.automation_id) == (admin.user_id, automation.id)
    history = await client.get(f"/api/v1/pages/{page}/history", headers=admin.headers)
    assert history.status_code == 200, history.text
    version = history.json()["versions"][0]
    assert version["author"]["id"] == admin.user_id
    assert version["automation"] == {"id": str(automation.id), "name": "Writer"}


async def test_author_left(
    engine_of: Any, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    shared = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Left"})
    workspace_id = shared.json()["id"]
    bob = await make_account(workspace_id, "owner")
    service: AutomationService = engine_of()
    automation = await service.create(
        UUID(workspace_id), UUID(bob.user_id), _manual([_notify("n")])
    )
    demoted = await client.patch(
        f"/api/v1/workspaces/{workspace_id}/members/{bob.user_id}",
        headers=admin.headers,
        json={"role": "editor"},
    )
    assert demoted.status_code == 200, demoted.text
    current = await service.get(automation.id)
    assert (current.state, current.suspended_reason) == ("suspended", "author_left")
    with pytest.raises(Refused):
        await service.resume(automation.id)
    reassigned = await client.post(
        f"/api/v1/automations/{automation.id}/reassign", headers=admin.headers
    )
    assert reassigned.status_code == 200, reassigned.text
    assert reassigned.json()["author_id"] == admin.user_id
    assert reassigned.json()["state"] == "active"


async def _write_doc(context: Any, config: dict[str, Any]) -> dict[str, Any]:
    """A module's action that writes the document it is given (#543)."""
    doc: Doc[Any] = Doc()
    doc["note"] = note = Text()
    note += "written by a module"
    await context.write(str(config["doc"]), doc.get_update())
    return {}


def _module_actions(registry: Any) -> None:
    if "x.scoped.write" not in registry.actions:
        registry.add_action(
            replace(
                Action(
                    "x.scoped.write",
                    "Write",
                    settings=(Setting("doc", required=True),),
                    run=_write_doc,
                ),
                module="scoped",
            )
        )


def _writing(doc: str) -> Draft:
    return _manual(
        [{"id": "w", "type": "action", "action": "x.scoped.write", "config": {"doc": doc}}]
    )


async def test_editor_becomes_author_and_run_now_acts_as_runner(
    engine_of: Any,
    client: httpx.AsyncClient,
    admin: Account,
    make_account: MakeAccount,
    migrated: str,
) -> None:
    """#543: who decided what an automation does is who it acts as."""
    shared = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Two"})
    workspace_id = shared.json()["id"]
    bob = await make_account(workspace_id, "owner")
    viewer = await make_account(workspace_id, "viewer")
    page = await attach_page(migrated, workspace_id)
    service: AutomationService = engine_of()
    step = {"id": "w", "type": "action", "action": "test.write", "config": {"page": page}}
    scheduled = Draft(
        name="Nightly",
        trigger={"type": "core.schedule", "config": {"every": "day", "time": "03:00"}},
        steps=[step],
    )
    automation = await service.create(UUID(workspace_id), UUID(admin.user_id), scheduled)
    edited = await service.update(automation.id, scheduled, UUID(bob.user_id))
    assert edited.author_id == UUID(bob.user_id)

    # "Run now" acts as the person who clicks, whatever the trigger.
    by_hand = await service.start(automation.id, triggered_by=UUID(viewer.user_id), in_person=True)
    # Otherwise the run of a schedule acts as the author.
    by_trigger = await service.start(automation.id, triggered_by=UUID(viewer.user_id))
    await service.run_due()
    assert (await service.get_run(by_hand.id)).error == "The automation may not change this page."
    assert (await service.get_run(by_trigger.id)).state == "succeeded"


async def test_module_scope_applies_to_existing_automations(
    engine_of: Any, client: httpx.AsyncClient, admin: Account, migrated: str
) -> None:
    """#543: a module limited to other workspaces no longer runs, and is suspended."""
    service: AutomationService = engine_of()
    _module_actions(service.registry)
    workspaces = []
    for name in ("Kept", "Excluded"):
        made = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": name})
        workspaces.append(made.json()["id"])
    kept = workspaces[0]
    automations = [
        await service.create(UUID(w), UUID(admin.user_id), _writing(await attach_page(migrated, w)))
        for w in workspaces
    ]

    async def allowed(module: str, workspace_id: UUID) -> bool:
        return module != "scoped" or str(workspace_id) == kept

    service.module_allowed = allowed
    run = await service.start(automations[1].id, triggered_by=UUID(admin.user_id))
    await service.run_due()
    done = await service.get_run(run.id)
    assert (done.state, done.error) == (
        "failed",
        "The module “scoped” is not available in this workspace.",
    )

    assert await service.suspend_for_module("scoped", kept=[kept]) == 1
    states = [(await service.get(a.id)).state for a in automations]
    assert states == ["active", "suspended"]
    assert (await service.get(automations[1].id)).suspended_reason == "module"


async def test_module_writes_only_pages_of_its_workspace(
    engine_of: Any, client: httpx.AsyncClient, admin: Account, migrated: str
) -> None:
    """#543: a module's action writes only pages of the automation's workspace."""
    service: AutomationService = engine_of()
    _module_actions(service.registry)
    here = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "A"})
    there = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "B"})
    workspace_id, other_id = here.json()["id"], there.json()["id"]
    targets = {
        "own page": await attach_page(migrated, workspace_id),
        "page of another workspace": await attach_page(migrated, other_id),
        "workspace tree": f"space-{workspace_id}",
        "not a page": "anything",
    }
    errors = {}
    for name, doc in targets.items():
        automation = await service.create(UUID(workspace_id), UUID(admin.user_id), _writing(doc))
        run = await service.start(automation.id, triggered_by=UUID(admin.user_id))
        await service.run_due()
        errors[name] = (await service.get_run(run.id)).error
    refused = "The automation may not change this page."
    assert errors == {
        "own page": None,
        "page of another workspace": refused,
        "workspace tree": refused,
        "not a page": refused,
    }


# --- API -------------------------------------------------------------------------------


async def test_api(
    services: Any, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    shared = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "API"})
    workspace_id = shared.json()["id"]
    editor = await make_account(workspace_id, "editor")
    catalog = await client.get("/api/v1/automations/catalog", headers=editor.headers)
    assert catalog.status_code == 200
    assert "core.notify" in [a["id"] for a in catalog.json()["actions"]]

    body = {
        "name": "Hello",
        "trigger": {"type": "core.manual"},
        "steps": [
            {
                "id": "n",
                "type": "action",
                "action": "core.notify",
                "config": {"to": ["trigger"], "title": "Hello {{trigger.who}}"},
            }
        ],
    }
    url = f"/api/v1/workspaces/{workspace_id}/automations"
    assert (await client.post(url, headers=editor.headers, json=body)).status_code == 403
    invalid = await client.post(
        url, headers=admin.headers, json={**body, "trigger": {"type": "nope"}}
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "automation_invalid"
    created = await client.post(url, headers=admin.headers, json=body)
    assert created.status_code == 201, created.text
    automation = created.json()
    assert automation["author_id"] == admin.user_id
    assert [a["id"] for a in (await client.get(url, headers=admin.headers)).json()] == [
        automation["id"]
    ]
    one = f"/api/v1/automations/{automation['id']}"
    assert (await client.get(one, headers=editor.headers)).status_code == 403
    outsider = await make_account()
    assert (await client.get(one, headers=outsider.headers)).status_code == 404

    paused = await client.post(f"{one}/pause", headers=admin.headers)
    assert paused.json()["state"] == "paused"
    refused = await client.post(f"{one}/run", headers=admin.headers, json={"data": {}})
    assert refused.status_code == 202
    assert (refused.json()["state"], refused.json()["reason"]) == ("refused", "paused")
    await client.post(f"{one}/resume", headers=admin.headers)
    started = await client.post(f"{one}/run", headers=admin.headers, json={"data": {"who": "Ana"}})
    assert started.json()["state"] == "queued"
    await services.automations.run_due()
    run = await client.get(f"{one}/runs/{started.json()['id']}", headers=admin.headers)
    assert run.json()["state"] == "succeeded", run.text
    titles = [n["title"] for n in await _notifications(client, admin)]
    assert "Hello Ana" in titles
    runs = await client.get(f"{one}/runs", headers=admin.headers)
    assert len(runs.json()) == 2
    listed = (await client.get(url, headers=admin.headers)).json()
    assert (listed[0]["last_run"]["id"], listed[0]["last_run"]["state"]) == (
        started.json()["id"],
        "succeeded",
    )

    renamed = await client.put(one, headers=admin.headers, json={**body, "name": "Renamed"})
    assert renamed.json()["name"] == "Renamed"
    assert (await client.delete(one, headers=admin.headers)).status_code == 204
    assert (await client.get(one, headers=admin.headers)).status_code == 404


async def test_purge(engine_of: Any, clock: Clock, make_account: MakeAccount) -> None:
    owner = await make_account()
    service: AutomationService = engine_of()
    automation = await service.create(
        UUID(owner.workspace_id), UUID(owner.user_id), _manual([_notify("n")])
    )
    await service.start(automation.id, triggered_by=UUID(owner.user_id))
    await service.run_due()
    clock.now += timedelta(days=91)
    assert await service.purge() >= 1
    assert await service.runs(automation.id) == []


# --- Modules (#226) --------------------------------------------------------------------


def test_modules_add_entries() -> None:
    from trameo.automations import AutomationModule, Condition, Trigger, add_modules

    async def check(context: Context, config: dict[str, Any]) -> bool:
        return True

    registry = core_registry()
    good = AutomationModule(
        "demo",
        "Demo",
        triggers=(Trigger("x.demo.ping", "Ping", where="both"),),
        conditions=(Condition("x.demo.always", "Always", check=check, where="local"),),
        actions=(Action("x.demo.write", "Write", run=_write),),
    )
    unprefixed = AutomationModule("bad", "Bad", actions=(Action("demo.write", "Write"),))
    clash = AutomationModule("other", "Other", actions=(Action("x.demo.write", "Again"),))
    twice = AutomationModule(
        "twice", "Twice", actions=(Action("x.twice.a", "A"), Action("x.twice.a", "A again"))
    )
    refused = add_modules(registry, [good, unprefixed, clash, twice])
    assert registry.actions["x.demo.write"].module == "demo"
    assert registry.triggers["x.demo.ping"].where == "both"
    assert registry.conditions["x.demo.always"].module == "demo"
    assert registry.actions["core.notify"].module == "core"
    assert len(refused) == 3
    assert "must start with “x.”" in refused[0]
    assert "already declared by “demo”" in refused[1]
    assert "x.twice.a" not in registry.actions
    # A module's entries are used like Trameo's own.
    registry.check_trigger({"type": "x.demo.ping"})
    registry.check_steps(
        [
            {
                "id": "c",
                "type": "if",
                "condition": {"type": "x.demo.always"},
                "then": [{"id": "w", "type": "action", "action": "x.demo.write", "config": {}}],
            }
        ]
    )


async def test_members_allowed_to_manage_their_automations(
    services: Any, client: httpx.AsyncClient, admin: Account, make_account: MakeAccount
) -> None:
    """#211: an owner grants "Manage automations" to an editor, who then creates and
    manages their own automations, sees the others but cannot change them or read their
    runs (#680)."""
    shared = await client.post("/api/v1/workspaces", headers=admin.headers, json={"name": "Dele"})
    workspace_id = shared.json()["id"]
    editor = await make_account(workspace_id, "editor")
    reader = await make_account(workspace_id, "viewer")
    members = f"/api/v1/workspaces/{workspace_id}/members"
    body = {"name": "Mine", "trigger": {"type": "core.manual"}, "steps": [_notify("n")]}
    url = f"/api/v1/workspaces/{workspace_id}/automations"
    owners = await client.post(url, headers=admin.headers, json={**body, "name": "Owner's"})
    theirs = f"/api/v1/automations/{owners.json()['id']}"

    def grant(account: Account, granted: bool, by: Account = admin) -> Any:
        return client.put(
            f"{members}/{account.user_id}/automations",
            headers=by.headers,
            json={"granted": granted},
        )

    assert (await client.get(url, headers=editor.headers)).status_code == 403
    assert (await grant(editor, True, by=editor)).status_code == 403
    assert (await grant(reader, True)).json()["code"] == "automations_for_editors"
    granted = await grant(editor, True)
    assert granted.status_code == 200, granted.text
    assert granted.json()["manages_automations"] is True
    listed = (await client.get(members, headers=editor.headers)).json()
    assert {m["user_id"]: m["manages_automations"] for m in listed}[editor.user_id] is True

    mine = await client.post(url, headers=editor.headers, json=body)
    assert mine.status_code == 201, mine.text
    one = f"/api/v1/automations/{mine.json()['id']}"
    seen = {
        a["name"]: a["can_manage"] for a in (await client.get(url, headers=editor.headers)).json()
    }
    assert seen == {"Mine": True, "Owner's": False}
    seen = (await client.get(theirs, headers=editor.headers)).json()
    assert seen["can_manage"] is False
    # Its kind of trigger, never its settings (#717).
    assert seen["trigger"] == {"type": "core.manual"}
    assert seen["steps"] == []
    # Reads the runs of their own automation, never another member's (#680).
    assert (await client.get(f"{one}/runs", headers=editor.headers)).status_code == 200
    for method, path in (
        ("get", f"{theirs}/runs"),
        ("put", theirs),
        ("delete", theirs),
        ("post", f"{theirs}/pause"),
        ("post", f"{theirs}/run"),
        ("post", f"{theirs}/reassign"),
    ):
        kwargs: dict[str, Any] = {"json": body} if method == "put" else {}
        refused = await client.request(method, path, headers=editor.headers, **kwargs)
        assert refused.json()["code"] == "automation_not_yours", (method, path)
    assert (await client.post(f"{one}/pause", headers=editor.headers)).json()["state"] == "paused"
    assert (await client.post(f"{one}/resume", headers=editor.headers)).json()["state"] == "active"
    # The owners still manage it.
    assert (await client.get(url, headers=admin.headers)).json()[0]["can_manage"] is True

    # Revoked: the editor's automations are suspended, and they manage none.
    assert (await grant(editor, False)).json()["manages_automations"] is False
    assert (await client.get(url, headers=editor.headers)).status_code == 403
    current = await services.automations.get(UUID(mine.json()["id"]))
    assert (current.state, current.suspended_reason) == ("suspended", "author_left")

    # Granted again, then made a reader: the permission goes with the role.
    await grant(editor, True)
    await client.patch(
        f"{members}/{editor.user_id}", headers=admin.headers, json={"role": "viewer"}
    )
    assert editor.user_id not in {
        str(u) for u in await services.automations.managers(UUID(workspace_id))
    }


async def test_a_workspace_holds_so_many_automations(
    client: httpx.AsyncClient, alice: Account, monkeypatch: pytest.MonkeyPatch
) -> None:
    from trameo.automations import service

    monkeypatch.setattr(service, "MAX_AUTOMATIONS", 1)
    url = f"/api/v1/workspaces/{alice.workspace_id}/automations"
    body = {"name": "One", "trigger": {"type": "core.manual"}, "steps": []}
    first = await client.post(url, headers=alice.headers, json=body)
    assert first.status_code == 201, first.text
    second = await client.post(url, headers=alice.headers, json=body)
    assert (second.status_code, second.json()["code"]) == (409, "too_many_automations")
    # Deleting one makes room.
    one = f"/api/v1/automations/{first.json()['id']}"
    assert (await client.delete(one, headers=alice.headers)).status_code == 204
    assert (await client.post(url, headers=alice.headers, json=body)).status_code == 201


async def test_nothing_runs_for_a_disabled_account(
    engine_of: Any, services: Any, make_account: MakeAccount
) -> None:
    owner = await make_account()
    service: AutomationService = engine_of()
    automation = await service.create(
        UUID(owner.workspace_id), UUID(owner.user_id), _manual([_notify("say", "Hello")])
    )
    async with services.engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET disabled_at = now() WHERE id = :id"), {"id": owner.user_id}
        )
    run = await service.start(automation.id, {})
    assert run is not None
    assert (run.state, run.reason) == ("refused", "author_left")
    assert (await service.get(automation.id)).state == "suspended"
    async with services.engine.connect() as conn:
        kept = await conn.scalar(
            text("SELECT definition FROM automation_runs WHERE id = :id"), {"id": run.id}
        )
    assert kept == []
