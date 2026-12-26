"""Notifications (ADR 0043): preferences per event type, channel and severity, delivery
with retries, digests, quiet hours, failing channels, and the API of the settings."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text

from tests.conftest import Account, MakeAccount
from trameo.core.mail import SmtpConfig
from trameo.core.notify import Event
from trameo.jobs.notifications import NotificationDirectory
from trameo.notifications import (
    AI_KEY_ORDER,
    CHANNEL_FAILING,
    EMAIL,
    MENTION,
    ChannelKind,
    DeliveryError,
    Message,
    NotificationService,
    QuietHours,
    Recipient,
    after_quiet,
    core_registry,
    email_kind,
    next_digest,
)

# --- Times -----------------------------------------------------------------------------


def _at(hour: int, minute: int = 0, day: int = 10) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def test_quiet_hours_across_midnight() -> None:
    quiet = QuietHours(True, time(22, 0), time(7, 0), urgent=True)
    assert after_quiet(_at(21, 59), "UTC", quiet, "high") == _at(21, 59)
    assert after_quiet(_at(23, 0), "UTC", quiet, "high") == _at(7, 0, day=11)
    assert after_quiet(_at(3, 0), "UTC", quiet, "normal") == _at(7, 0)
    # Urgent goes through, unless the member holds it too.
    assert after_quiet(_at(23, 0), "UTC", quiet, "urgent") == _at(23, 0)
    held = QuietHours(True, time(22, 0), time(7, 0), urgent=False)
    assert after_quiet(_at(23, 0), "UTC", held, "urgent") == _at(7, 0, day=11)
    # In the member's zone: 23:00 UTC is midnight in Zurich (winter).
    assert after_quiet(_at(20, 0), "Europe/Zurich", quiet, "low") == _at(20, 0)
    assert after_quiet(_at(23, 0), "Europe/Zurich", quiet, "low") == _at(6, 0, day=11)
    assert after_quiet(_at(23, 0), "UTC", QuietHours(), "low") == _at(23, 0)


def test_quiet_hours_within_a_day() -> None:
    quiet = QuietHours(True, time(12, 0), time(14, 0))
    assert after_quiet(_at(13, 0), "UTC", quiet, "normal") == _at(14, 0)
    assert after_quiet(_at(14, 0), "UTC", quiet, "normal") == _at(14, 0)


def test_next_digest() -> None:
    assert next_digest(_at(10, 30), "hourly", time(8, 0), "UTC") == _at(11, 0)
    assert next_digest(_at(7, 59), "daily", time(8, 0), "UTC") == _at(8, 0)
    assert next_digest(_at(8, 0), "daily", time(8, 0), "UTC") == _at(8, 0, day=11)
    # 08:00 in Zurich is 07:00 UTC in winter.
    assert next_digest(_at(10, 0), "daily", time(8, 0), "Europe/Zurich") == _at(7, 0, day=11)


# --- Service ---------------------------------------------------------------------------


@dataclass
class Clock:
    now: datetime = field(default_factory=lambda: _at(10, 0))

    def __call__(self) -> datetime:
        return self.now


@dataclass
class Outbox:
    """A fake e-mail channel: records what it sends, or fails while `error` is set."""

    sent: list[tuple[str, list[Message], bool]] = field(default_factory=list)
    error: str | None = None

    async def send(
        self,
        recipient: Recipient,
        config: Mapping[str, Any],
        messages: list[Message],
        digest: bool,
        channel_id: UUID,
    ) -> None:
        if self.error is not None:
            raise DeliveryError(self.error)
        self.sent.append((recipient.email, messages, digest))


Build = Callable[[Outbox], tuple[NotificationService, Clock]]


@pytest.fixture
def build(app: FastAPI) -> Build:
    services = app.state.services

    def make(outbox: Outbox) -> tuple[NotificationService, Clock]:
        registry = core_registry(None)
        registry.kinds[EMAIL] = ChannelKind(
            EMAIL, "E-mail", outbox.send, supports_digest=True, builtin=True
        )
        directory = NotificationDirectory(
            services.settings, services.identity, services.access, services.documents
        )
        clock = Clock()
        service = NotificationService(
            services.engine, registry, directory, "https://notes.example.org", clock=clock
        )
        return service, clock

    return make


@pytest.fixture(autouse=True)
async def _clear(app: FastAPI) -> None:
    """Each test delivers only its own notifications."""
    async with app.state.services.engine.begin() as conn:
        await conn.execute(text("DELETE FROM notifications"))


async def test_defaults_bell_and_email(app: FastAPI, alice: Account, build: Build) -> None:
    outbox = Outbox()
    service, _ = build(outbox)
    user = UUID(alice.user_id)
    # High: the bell and e-mail accept it by default.
    assert await service.notify([Event(AI_KEY_ORDER, [user])]) == 1
    # Normal: the bell only.
    await service.notify([Event(AI_KEY_ORDER, [user], severity="normal")])
    # Nobody is told of their own actions.
    assert await service.notify([Event(AI_KEY_ORDER, [user], actor_id=alice.user_id)]) == 0
    bell = await service.bell(user)
    assert [(n.event_type, n.severity) for n in bell] == [
        (AI_KEY_ORDER, "normal"),
        (AI_KEY_ORDER, "high"),
    ]
    report = await service.deliver_due()
    assert (report.sent, report.failed) == (1, 0)
    [(to, [message], digest)] = outbox.sent
    assert (to, digest) == (alice.email, False)
    assert message.title == "An administrator changed the order in which AI keys are used"
    assert message.severity == "high"
    # Nothing left to send.
    assert (await service.deliver_due()).taken == 0


async def test_dedup_and_grouping(alice: Account, build: Build) -> None:
    service, clock = build(Outbox())
    user = UUID(alice.user_id)
    once = Event(AI_KEY_ORDER, [user], severity="low", dedup_key="same")
    assert await service.notify([once]) == 1
    assert await service.notify([once]) == 0
    # A failing channel is grouped per channel for a day, while unread.
    failing = Event(CHANNEL_FAILING, [user], payload={"kind": "email"}, group_key="c1")
    await service.notify([failing, failing])
    clock.now += timedelta(hours=2)
    await service.notify([failing])
    grouped = [n for n in await service.bell(user) if n.event_type == CHANNEL_FAILING]
    assert [n.count for n in grouped] == [3]
    await service.mark_read(user, [grouped[0].id])
    await service.notify([failing])
    assert [n.count for n in await service.bell(user) if n.event_type == CHANNEL_FAILING] == [
        1,
        3,
    ]


async def test_retries_then_failing_channel(alice: Account, build: Build) -> None:
    outbox = Outbox(error="connection refused")
    service, clock = build(outbox)
    user = UUID(alice.user_id)
    for _ in range(3):
        await service.notify([Event(AI_KEY_ORDER, [user], severity="urgent")])
    # First try, then three retries after 1, 5 and 30 minutes.
    for delay in (0, 1, 5, 30):
        clock.now += timedelta(minutes=delay)
        report = await service.deliver_due()
        assert report.taken == 3, delay
    assert (report.failed, report.retried) == (3, 0)
    settings = await service.settings(user)
    email = next(c for c in settings.channels if c.kind == EMAIL)
    assert email.failing_since is not None
    assert email.last_error == "connection refused"
    # The member is told on the bell, whatever the filters, once.
    failing = [n for n in await service.bell(user) if n.event_type == CHANNEL_FAILING]
    assert len(failing) == 1
    assert failing[0].payload["error"] == "connection refused"
    # A delivery that works clears the state.
    outbox.error = None
    await service.notify([Event(AI_KEY_ORDER, [user], severity="urgent")])
    assert (await service.deliver_due()).sent == 1
    email = next(c for c in (await service.settings(user)).channels if c.kind == EMAIL)
    assert (email.failing_since, email.last_error) == (None, None)


async def test_digest_and_quiet_hours(alice: Account, build: Build) -> None:
    outbox = Outbox()
    service, clock = build(outbox)
    user = UUID(alice.user_id)
    settings = await service.settings(user)
    email = next(c for c in settings.channels if c.kind == EMAIL)
    await service.update_channel(user, email.id, delivery_mode="daily", digest_time=time(8, 0))
    await service.notify([Event(AI_KEY_ORDER, [user])])
    await service.notify([Event(AI_KEY_ORDER, [user], severity="high", dedup_key="b")])
    # Urgent does not wait for the digest.
    await service.notify([Event(AI_KEY_ORDER, [user], severity="urgent", dedup_key="c")])
    assert (await service.deliver_due()).sent == 1
    assert outbox.sent[-1][1][0].severity == "urgent"
    clock.now = _at(8, 0, day=11)
    assert (await service.deliver_due()).sent == 2
    [_, messages, digest] = outbox.sent[-1]
    assert (len(messages), digest) == (2, True)

    # Quiet hours (the account's zone is the instance's, UTC): held until they end.
    await service.update_channel(user, email.id, delivery_mode="immediate")
    await service.set_quiet(user, QuietHours(True, time(22, 0), time(7, 0), urgent=True))
    clock.now = _at(23, 0, day=11)
    await service.notify([Event(AI_KEY_ORDER, [user], dedup_key="d")])
    await service.notify([Event(AI_KEY_ORDER, [user], severity="urgent", dedup_key="e")])
    assert (await service.deliver_due()).sent == 1
    clock.now = _at(7, 0, day=12)
    assert (await service.deliver_due()).sent == 1


async def test_suggested_channels_only_narrow(alice: Account, build: Build) -> None:
    outbox = Outbox()
    service, _ = build(outbox)
    user = UUID(alice.user_id)
    # Suggesting e-mail for a low notification does not send it: the member refuses low.
    await service.notify([Event(AI_KEY_ORDER, [user], severity="low", channels=[EMAIL])])
    # Suggesting only the bell keeps a high one off e-mail.
    await service.notify(
        [Event(AI_KEY_ORDER, [user], severity="high", channels=["bell"], dedup_key="x")]
    )
    await service.deliver_due()
    assert outbox.sent == []


async def test_email_without_smtp_is_unavailable() -> None:
    assert email_kind(None).send is None
    assert email_kind(SmtpConfig("smtp.example.org")).send is not None


# --- API -------------------------------------------------------------------------------


async def test_settings_api(
    app: FastAPI, client: httpx.AsyncClient, make_account: MakeAccount, build: Build
) -> None:
    bob = await make_account()
    response = await client.get("/api/v1/notifications/settings", headers=bob.headers)
    assert response.status_code == 200, response.text
    settings = response.json()
    assert [c["kind"] for c in settings["channels"]] == ["bell", "email"]
    bell, email = settings["channels"]
    # No SMTP in the tests: e-mail is shown, unavailable.
    assert (bell["available"], email["available"]) == (True, False)
    assert "notifications.test" not in [e["id"] for e in settings["event_types"]]
    cell = next(
        p
        for p in settings["preferences"]
        if p["event_type"] == "comments.mention" and p["channel_id"] == email["id"]
    )
    assert cell == {
        "event_type": "comments.mention",
        "channel_id": email["id"],
        "severities": ["high", "urgent"],
        "default": True,
    }
    assert settings["quiet_hours"] == {
        "enabled": False,
        "start": "22:00",
        "end": "07:00",
        "urgent": True,
    }

    # The bell refuses the AI key order below urgent.
    changed = await client.put(
        "/api/v1/notifications/preferences",
        headers=bob.headers,
        json={
            "cells": [
                {"event_type": "ai.key_order", "channel_id": bell["id"], "severities": ["urgent"]}
            ]
        },
    )
    assert changed.status_code == 200, changed.text
    service, _ = build(Outbox())
    await service.notify([Event(AI_KEY_ORDER, [UUID(bob.user_id)])])
    listed = (await client.get("/api/v1/notifications", headers=bob.headers)).json()
    assert listed["items"] == []
    # Back to the default.
    await client.put(
        "/api/v1/notifications/preferences",
        headers=bob.headers,
        json={
            "cells": [{"event_type": "ai.key_order", "channel_id": bell["id"], "severities": None}]
        },
    )
    await service.notify([Event(AI_KEY_ORDER, [UUID(bob.user_id)], dedup_key="again")])
    listed = (await client.get("/api/v1/notifications", headers=bob.headers)).json()
    assert [(i["event_type"], i["severity"]) for i in listed["items"]] == [("ai.key_order", "high")]
    assert listed["items"][0]["title"] == (
        "An administrator changed the order in which AI keys are used"
    )
    # Not of a workspace the token reaches.
    made = await client.post(
        "/api/v1/me/tokens",
        headers=bob.headers,
        json={"name": "t", "access": "read", "workspace_ids": [bob.workspace_id]},
    )
    seen = await client.get(
        "/api/v1/notifications", headers={"Authorization": f"Bearer {made.json()['token']}"}
    )
    assert seen.json()["items"] == []

    # A failing channel cannot be refused on the bell.
    locked = await client.put(
        "/api/v1/notifications/preferences",
        headers=bob.headers,
        json={
            "cells": [{"event_type": CHANNEL_FAILING, "channel_id": bell["id"], "severities": []}]
        },
    )
    assert (locked.status_code, locked.json()["code"]) == (422, "notification_refused")
    # The bell cannot be disabled; e-mail can, and gets a daily digest.
    off = await client.patch(
        f"/api/v1/notifications/channels/{bell['id']}", headers=bob.headers, json={"enabled": False}
    )
    assert off.status_code == 422
    digest = await client.patch(
        f"/api/v1/notifications/channels/{email['id']}",
        headers=bob.headers,
        json={"delivery_mode": "daily", "digest_time": "07:30"},
    )
    assert digest.json()["delivery_mode"] == "daily"
    assert digest.json()["digest_time"] == "07:30"
    # Someone else's channel does not exist.
    other = await make_account()
    assert (
        await client.patch(
            f"/api/v1/notifications/channels/{email['id']}",
            headers=other.headers,
            json={"enabled": False},
        )
    ).status_code == 404

    # Quiet hours.
    quiet = await client.put(
        "/api/v1/notifications/quiet-hours",
        headers=bob.headers,
        json={"enabled": True, "start": "21:30", "end": "06:45", "urgent": False},
    )
    assert quiet.json()["quiet_hours"] == {
        "enabled": True,
        "start": "21:30",
        "end": "06:45",
        "urgent": False,
    }

    # Tests: the bell gets one; e-mail says why it cannot.
    sent = await client.post(
        f"/api/v1/notifications/channels/{bell['id']}/test",
        headers=bob.headers,
        json={"severity": "low"},
    )
    assert sent.json() == {"ok": True, "error": None}
    listed = (await client.get("/api/v1/notifications", headers=bob.headers)).json()
    assert listed["items"][0]["event_type"] == "notifications.test"
    assert listed["items"][0]["title"] == "Test notification"
    failed = await client.post(
        f"/api/v1/notifications/channels/{email['id']}/test", headers=bob.headers, json={}
    )
    assert failed.json() == {"ok": False, "error": "unavailable"}


def test_email_in_the_members_language() -> None:
    from trameo.notifications.catalog import _plain

    first = Message(
        "Alice vous a mentionné dans « Plan »", "Voir <ceci>", "urgent", "https://x/p/1"
    )
    subject, body, html = _plain([first], "fr", digest=False)
    assert subject == "[Trameo] Urgent — Alice vous a mentionné dans « Plan »"
    assert "Ouvrir dans Trameo: https://x/p/1" in body
    assert "Mon compte → Notifications" in body
    assert "Voir &lt;ceci&gt;" in html
    second = Message("Test", "", "low", None)
    subject, body, _ = _plain([first, second], "en", digest=True)
    assert subject == "[Trameo] 2 notifications"
    assert "Open in Trameo: https://x/p/1" in body


async def test_a_page_bound_event_without_its_page_is_not_sent(
    app: FastAPI, alice: Account, build: Build, caplog: pytest.LogCaptureFixture
) -> None:
    """Its readers could not be checked (#558)."""
    service, _ = build(Outbox())
    user = UUID(alice.user_id)
    assert await service.notify([Event(MENTION, [user], payload={"page_title": "Plan"})]) == 0
    assert "without a page" in caplog.text
    assert await service.bell(user) == []
