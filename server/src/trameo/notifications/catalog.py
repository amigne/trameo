"""The event types and channel kinds of the core (ADR 0037), and their words in English
and French. Later modules declare theirs the same way."""

import asyncio
from collections.abc import Mapping
from datetime import timedelta
from html import escape
from typing import Any

from trameo.core.i18n import speaking, tr
from trameo.core.mail import MailError, SmtpConfig, send
from trameo.notifications.registry import (
    ALL,
    BELL,
    EMAIL,
    ChannelKind,
    DeliveryError,
    EventType,
    Message,
    Recipient,
    Registry,
    Rendered,
)

MENTION = "comments.mention"
REPLY = "comments.reply"
AI_KEY_ORDER = "ai.key_order"
CHANNEL_FAILING = "notifications.channel_failing"
TEST = "notifications.test"


def _who(ctx: Mapping[str, Any]) -> str:
    return str(ctx.get("actor") or tr("Someone"))


def _grouped(title: str, n: Mapping[str, Any]) -> str:
    count = int(n.get("count") or 1)
    return title + tr(" ({count} times)", count=count) if count > 1 else title


def _excerpt(n: Mapping[str, Any]) -> str:
    return str((n.get("payload") or {}).get("excerpt") or "")


def _mention(n: Mapping[str, Any], ctx: Mapping[str, Any], language: str) -> Rendered:
    with speaking(language):
        title = tr("{actor} mentioned you in “{page}”", actor=_who(ctx), page=ctx.get("page"))
        return Rendered(_grouped(title, n), _excerpt(n))


def _reply(n: Mapping[str, Any], ctx: Mapping[str, Any], language: str) -> Rendered:
    with speaking(language):
        title = tr("{actor} replied in “{page}”", actor=_who(ctx), page=ctx.get("page"))
        return Rendered(_grouped(title, n), _excerpt(n))


def _key_order(n: Mapping[str, Any], ctx: Mapping[str, Any], language: str) -> Rendered:
    with speaking(language):
        return Rendered(tr("An administrator changed the order in which AI keys are used"))


def kind_name(kind: str) -> str:
    """A channel kind in words, in the current language."""
    if kind == EMAIL:
        return tr("e-mail")
    if kind == BELL:
        return tr("bell")
    return kind


def _failing(n: Mapping[str, Any], ctx: Mapping[str, Any], language: str) -> Rendered:
    payload = n.get("payload") or {}
    with speaking(language):
        channel = str(payload.get("channel") or "") or kind_name(str(payload.get("kind") or ""))
        return Rendered(
            tr("Notifications cannot be sent to “{channel}”", channel=channel),
            tr("The last attempts failed: {error}", error=payload.get("error") or ""),
        )


def severity_word(severity: str) -> str:
    match severity:
        case "low":
            return tr("low")
        case "high":
            return tr("high")
        case "urgent":
            return tr("urgent")
        case _:
            return tr("normal")


def _test(n: Mapping[str, Any], ctx: Mapping[str, Any], language: str) -> Rendered:
    with speaking(language):
        severity = severity_word(str(ctx.get("severity") or "normal"))
        return Rendered(
            tr("Test notification"),
            tr("This channel works. Severity: {severity}.", severity=severity),
        )


def core_event_types() -> list[EventType]:
    return [
        EventType(
            MENTION,
            "Mentions",
            "Someone mentioned you in a comment.",
            _mention,
            default_severity="normal",
            page_bound=True,
        ),
        EventType(
            REPLY,
            "Replies",
            "A new comment in a thread you opened or wrote in.",
            _reply,
            default_severity="low",
            page_bound=True,
        ),
        EventType(
            AI_KEY_ORDER,
            "AI key order",
            "An administrator changed the order in which AI keys are used.",
            _key_order,
            default_severity="high",
        ),
        EventType(
            CHANNEL_FAILING,
            "Failing channels",
            "One of your channels keeps failing.",
            _failing,
            default_severity="high",
            group_window=timedelta(days=1),
            locked=frozenset({BELL}),
            defaults={BELL: ALL},
        ),
        EventType(
            TEST,
            "Test",
            "A test sent from the settings.",
            _test,
            configurable=False,
        ),
    ]


def _plain(messages: list[Message], language: str, digest: bool) -> tuple[str, str, str]:
    with speaking(language):
        footer = tr("To choose what you receive: My account → Notifications, in Trameo.")
        open_label = tr("Open in Trameo")
        if digest and len(messages) > 1:
            subject = tr("{count} notifications", count=len(messages))
        else:
            first = messages[0]
            urgent = tr("Urgent") + " — " if first.severity == "urgent" else ""
            subject = urgent + first.title
    blocks = []
    html_blocks = []
    for m in messages:
        lines = [m.title]
        parts = [f"<p><strong>{escape(m.title)}</strong></p>"]
        if m.body:
            lines.append(m.body)
            parts.append(f"<p>{escape(m.body)}</p>")
        if m.link:
            lines.append(f"{open_label}: {m.link}")
            parts.append(f'<p><a href="{escape(m.link, quote=True)}">{escape(open_label)}</a></p>')
        blocks.append("\n".join(lines))
        html_blocks.append("".join(parts))
    text = "\n\n".join(blocks) + "\n\n-- \n" + footer + "\n"
    html = (
        "<!doctype html><html><body>"
        + "<hr>".join(html_blocks)
        + f'<hr><p style="color:#666;font-size:small">{escape(footer)}</p></body></html>'
    )
    return f"[Trameo] {subject}", text, html


def email_kind(smtp: SmtpConfig | None) -> ChannelKind:
    """E-mail to the address of the account; unavailable without SMTP settings."""

    async def deliver(
        recipient: Recipient, config: Mapping[str, Any], messages: list[Message], digest: bool
    ) -> None:
        if smtp is None:
            raise DeliveryError("mail is not configured on this server")
        subject, text, html = _plain(messages, recipient.language, digest)
        try:
            await asyncio.to_thread(send, smtp, recipient.email, subject, text, html, "Trameo")
        except MailError as exc:
            raise DeliveryError(str(exc) or type(exc).__name__) from exc

    return ChannelKind(
        EMAIL, "E-mail", deliver if smtp is not None else None, supports_digest=True, builtin=True
    )


def core_registry(smtp: SmtpConfig | None) -> Registry:
    registry = Registry()
    for event_type in core_event_types():
        registry.add_event_type(event_type)
    registry.add_kind(ChannelKind(BELL, "Bell", None, builtin=True))
    registry.add_kind(email_kind(smtp))
    return registry
