"""Event types and channel kinds (ADR 0043): declared in code, extended by later modules
(automations, extension modules through #226) without touching the others."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from trameo.core.notify import SEVERITIES, Severity

LOW, NORMAL, HIGH, URGENT = 1, 2, 4, 8
ALL = LOW | NORMAL | HIGH | URGENT
BIT: dict[Severity, int] = {"low": LOW, "normal": NORMAL, "high": HIGH, "urgent": URGENT}
LEVEL: dict[Severity, int] = {name: i for i, name in enumerate(SEVERITIES)}

BELL = "bell"
EMAIL = "email"
# ntfy and other push services through Apprise (#221).
APPRISE = "apprise"
# A JSON POST to a URL the member chooses (#223).
WEBHOOK = "webhook"
# Web Push to one browser or installed app (#222).
WEBPUSH = "webpush"

# What a channel kind accepts when neither the event type nor the member says otherwise.
KIND_DEFAULTS: dict[str, int] = {
    BELL: ALL,
    EMAIL: HIGH | URGENT,
    APPRISE: HIGH | URGENT,
    WEBHOOK: ALL,
}


def mask_of(severities: list[Severity] | tuple[Severity, ...]) -> int:
    out = 0
    for name in severities:
        out |= BIT[name]
    return out


def severities_of(mask: int) -> list[Severity]:
    return [name for name in SEVERITIES if mask & BIT[name]]


def severity_name(level: int) -> Severity:
    return SEVERITIES[max(0, min(level, len(SEVERITIES) - 1))]


@dataclass(frozen=True, slots=True)
class Rendered:
    """A notification put into words, in one language."""

    title: str
    body: str = ""


# (notification, context, language) → message; the context holds `actor` and `page`
# (names resolved at delivery) and `count`.
Renderer = Callable[[Mapping[str, Any], Mapping[str, Any], str], Rendered]


@dataclass(frozen=True, slots=True)
class EventType:
    id: str
    # English label and description; the interface translates the known ones.
    label: str
    description: str
    render: Renderer
    default_severity: Severity = "normal"
    page_bound: bool = False
    # Events of one group key, within this window, update one notification.
    group_window: timedelta | None = None
    # Default accepted severities per channel kind, over `KIND_DEFAULTS`.
    defaults: Mapping[str, int] = field(default_factory=dict)
    # Channel kinds on which it cannot be refused (a failing channel, on the bell).
    locked: frozenset[str] = frozenset()
    # Shown in the preferences grid (the test notification is not).
    configurable: bool = True

    def default_for(self, kind: str) -> int:
        if kind in self.defaults:
            return self.defaults[kind]
        return KIND_DEFAULTS.get(kind, 0)


@dataclass(frozen=True, slots=True)
class Message:
    """One delivery, ready to send."""

    title: str
    body: str
    severity: Severity
    link: str | None
    # For channels that pass structured data on (webhooks).
    event_type: str = ""
    page_id: Any = None
    workspace_id: Any = None
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Recipient:
    user_id: Any
    email: str
    name: str
    language: str
    time_zone: str


class DeliveryError(Exception):
    """A channel could not deliver; the message says why, for the member."""


class ChannelGone(DeliveryError):
    """The channel will never work again (an expired push subscription): it is removed."""


@dataclass(frozen=True, slots=True)
class ChannelKind:
    id: str
    label: str
    # Sends one message, or a digest of several, to a recipient through a channel whose
    # settings and id are given (its secrets are sealed for that id). Raises
    # `DeliveryError`.
    send: (
        Callable[[Recipient, Mapping[str, Any], list[Message], bool, UUID], Awaitable[None]] | None
    )
    supports_digest: bool = False
    # Built-in kinds exist once per account (bell, e-mail).
    builtin: bool = False
    # Kinds a member adds: checks and stores the settings they give, over the stored ones
    # (secrets sealed for the channel's id). Raises `ValueError` with a code for the member.
    configure: Callable[[Mapping[str, Any], Mapping[str, Any], UUID], dict[str, Any]] | None = None
    # What the member may see of the stored settings (never a secret).
    describe: Callable[[Mapping[str, Any]], dict[str, Any]] | None = None


class Registry:
    def __init__(self) -> None:
        self.event_types: dict[str, EventType] = {}
        self.kinds: dict[str, ChannelKind] = {}

    def add_event_type(self, event_type: EventType) -> None:
        if event_type.id in self.event_types:
            raise ValueError(f"event type {event_type.id} already declared")
        self.event_types[event_type.id] = event_type

    def add_kind(self, kind: ChannelKind) -> None:
        if kind.id in self.kinds:
            raise ValueError(f"channel kind {kind.id} already declared")
        self.kinds[kind.id] = kind
