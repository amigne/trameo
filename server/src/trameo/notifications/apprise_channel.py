"""Channel to ntfy and other push services through Apprise (#221).

A member gives one Apprise URL per channel (`ntfys://token@ntfy.example.org/topic`). The
URL is sealed with the instance master key and never shown again: the member sees its
scheme and host. Apprise's HTTP calls go through the address guard (`guarded_sockets`),
and only services reached over HTTP are accepted.
"""

import asyncio
import logging
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

from trameo.core.crypto import KeyBox
from trameo.core.i18n import speaking, tr
from trameo.core.network import AddressPolicy, BlockedAddress, guarded_sockets
from trameo.notifications.registry import (
    APPRISE,
    ChannelKind,
    DeliveryError,
    Message,
    Recipient,
)
from trameo.notifications.sealed import seal, unseal

# Services Apprise reaches over HTTP(S); others (mail, XMPP, raw sockets…) would bypass
# the address guard.
SCHEMES = frozenset(
    {
        "apprise",
        "apprises",
        "bark",
        "barks",
        "discord",
        "form",
        "forms",
        "gchat",
        "gotify",
        "gotifys",
        "json",
        "jsons",
        "lark",
        "matrix",
        "matrixs",
        "mmost",
        "mmosts",
        "ntfy",
        "ntfys",
        "pbul",
        "pover",
        "revolt",
        "revolts",
        "rocket",
        "rockets",
        "signal",
        "signals",
        "slack",
        "tgram",
        "xml",
        "xmls",
        "zulip",
    }
)
MAX_URL = 2000
NTFY_PRIORITY = {"low": "low", "normal": "default", "high": "high", "urgent": "max"}
GOTIFY_PRIORITY = {"low": "low", "normal": "normal", "high": "high", "urgent": "emergency"}


class ChannelSettingsError(ValueError):
    """Settings a channel kind refuses; the message is for the member."""


def summary(url: str) -> str:
    """What the member sees of a sealed URL: its scheme, and its host when it is a name
    (some services carry a token where the host would be)."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    shown = host if "." in host and not parts.username and not parts.password else "…"
    return f"{parts.scheme}://{shown}"


def check(url: str) -> str:
    url = url.strip()
    if not url or len(url) > MAX_URL:
        raise ChannelSettingsError("invalid_url")
    scheme = urlsplit(url).scheme.lower()
    if scheme not in SCHEMES:
        raise ChannelSettingsError("unsupported_service")
    if _one_service(url) is None:
        raise ChannelSettingsError("invalid_url")
    return url


def _one_service(url: str) -> Any:
    """Apprise reads several services from one text (separated by spaces or commas): the
    URL must give exactly one, of an allowed kind (#364). None otherwise."""
    import apprise

    target = apprise.Apprise()
    if not target.add(url) or len(target) != 1:
        return None
    if not all(_schemes_of(service) & SCHEMES for service in target):
        return None
    if any(_names_a_file(service) for service in target):
        return None
    return target


def _names_a_file(service: Any) -> bool:
    """Whether the URL gives the service a file of its own (`template=`): it would be one of
    the server."""
    import apprise

    return any(
        isinstance(value, apprise.AppriseAttachment) and len(value) > 0
        for value in vars(service).values()
    )


def _schemes_of(service: Any) -> set[str]:
    declared: Any = (
        getattr(service, "secure_protocol", None),
        getattr(service, "protocol", None),
    )
    found: set[str] = set()
    for value in declared:
        if isinstance(value, str):
            found.add(value.lower())
        elif isinstance(value, (list, tuple, set)):
            found.update(str(item).lower() for item in value)
    return found


def with_priority(url: str, severity: str) -> str:
    """ntfy and Gotify have priorities: the severity, unless the URL sets one."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    table = (
        NTFY_PRIORITY
        if scheme in ("ntfy", "ntfys")
        else GOTIFY_PRIORITY
        if scheme in ("gotify", "gotifys")
        else None
    )
    if table is None:
        return url
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(key.lower() == "priority" for key, _ in query):
        return url
    query.append(("priority", table.get(severity, table["normal"])))
    return urlunsplit(parts._replace(query=urlencode(query)))


def compose(messages: list[Message], language: str, title_only: bool) -> tuple[str, str]:
    """Title and body of one push; with `title_only`, no page text: titles and links."""
    with speaking(language):
        open_label = tr("Open in Trameo")
        if len(messages) > 1:
            title = tr("{count} notifications", count=len(messages))
        else:
            title = messages[0].title
    if len(messages) == 1:
        m = messages[0]
        lines = [] if title_only or not m.body else [m.body]
        if m.link:
            lines.append(f"{open_label}: {m.link}")
        return title, "\n\n".join(lines) or title
    blocks = []
    for m in messages:
        lines = [f"• {m.title}"]
        if m.body and not title_only:
            lines.append(m.body)
        if m.link:
            lines.append(m.link)
        blocks.append("\n".join(lines))
    return title, "\n\n".join(blocks)


def _send(url: str, title: str, body: str, urgent: bool, policy: AddressPolicy) -> None:
    import apprise

    capture = apprise.LogCapture(level=logging.WARNING)  # type: ignore[no-untyped-call]
    with guarded_sockets(policy) as guard, capture as logs:
        try:
            # Checked again: a URL sealed before #364 may name several services.
            target = _one_service(url)
            if target is None:
                raise DeliveryError("invalid_url")
            sent = target.notify(
                body=body,
                title=title,
                notify_type=apprise.NotifyType.WARNING if urgent else apprise.NotifyType.INFO,
            )
        except BlockedAddress as exc:
            raise DeliveryError(f"address not allowed: {exc.host}") from exc
        if not sent and guard.blocked:
            raise DeliveryError(f"address not allowed: {guard.blocked[0]}")
        if not sent:
            text = logs.getvalue().strip().splitlines()
            # Without the time and level Apprise puts first.
            last = text[-1].split(" - ", 2)[-1] if text else "not sent"
            raise DeliveryError(last[:500])


def apprise_kind(box: KeyBox | None, policy: AddressPolicy) -> ChannelKind:
    """Unavailable without a master key (the URLs are sealed with it)."""

    def configure(
        incoming: Mapping[str, Any], previous: Mapping[str, Any], channel_id: UUID
    ) -> dict[str, Any]:
        if box is None:
            raise ChannelSettingsError("no_master_key")
        out: dict[str, Any] = dict(previous)
        url = incoming.get("url")
        if isinstance(url, str) and url.strip():
            url = check(url)
            out["url"] = seal(box, url, channel_id)
            out["summary"] = summary(url)
        elif "url" not in out:
            raise ChannelSettingsError("invalid_url")
        if "title_only" in incoming:
            out["title_only"] = bool(incoming["title_only"])
        out.setdefault("title_only", False)
        return out

    def describe(config: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "summary": config.get("summary", ""),
            "title_only": bool(config.get("title_only", False)),
        }

    async def deliver(
        recipient: Recipient,
        config: Mapping[str, Any],
        messages: list[Message],
        digest: bool,
        channel_id: UUID,
    ) -> None:
        if box is None:
            raise DeliveryError("no master key on this server")
        url = unseal(box, config.get("url"), channel_id, APPRISE)
        title_only = bool(config.get("title_only", False))
        title, body = compose(messages, recipient.language, title_only)
        severity = max(
            (m.severity for m in messages), key=list(NTFY_PRIORITY).index, default="normal"
        )
        await asyncio.to_thread(
            _send, with_priority(url, severity), title, body, severity == "urgent", policy
        )

    return ChannelKind(
        APPRISE,
        "Apprise",
        deliver if box is not None else None,
        supports_digest=True,
        configure=configure,
        describe=describe,
    )
