"""Instance settings of AI (ADR 0032), stored as JSON: an unknown or missing value takes its
default, so a setting added later needs no migration."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Final, Literal, get_args

from trameo.ai.prices import MAX_PRICES, SHIPPED, SHIPPED_CURRENCY, Price, read_price
from trameo.ai.providers import PROVIDERS

Level = Literal["personal", "workspace", "global"]
LEVELS: Final[tuple[Level, ...]] = get_args(Level)

Feature = Literal["chat", "write", "edit", "image"]
FEATURES: Final[tuple[Feature, ...]] = get_args(Feature)

DEFAULT_ORDER: Final[tuple[Level, ...]] = ("personal", "workspace", "global")
DEFAULT_RETENTION_MONTHS = 12
MAX_NETWORKS = 50


@dataclass(frozen=True, slots=True)
class AiSettings:
    enabled: bool = True
    """False: AI is off for the whole instance."""
    order: tuple[Level, ...] = DEFAULT_ORDER
    """Order in which the levels of keys are tried."""
    owners_custom_urls: bool = True
    """Workspace owners may give a custom endpoint."""
    people_custom_urls: bool = True
    """Each person may give a custom endpoint for their own key."""
    allowed_networks: tuple[str, ...] = ()
    """Hosts and networks that custom endpoints of owners and people may reach."""
    allowed_models: dict[str, tuple[str, ...]] = field(default_factory=dict)
    """Per provider, the models that may be used; a provider absent: all of them."""
    default_models: dict[str, str] = field(default_factory=dict)
    """Per feature, the preferred model, as `provider:model`."""
    retention_months: int = DEFAULT_RETENTION_MONTHS
    """How long chat messages are kept; 0: forever."""
    embedding_key: str | None = None
    """The global key that embeds pages for semantic search (ADR 0033); None: no index."""
    embedding_model: str | None = None
    """The embedding model of that key."""
    semantic_enabled: bool = True
    """False: the index is kept but neither updated nor searched."""
    currency: str = SHIPPED_CURRENCY
    """The currency of prices, costs and money quotas (#76), an ISO 4217 code."""
    prices: tuple[Price, ...] | None = None
    """The administrator's prices; None: the list shipped with Trameo."""

    @property
    def price_list(self) -> tuple[Price, ...]:
        """The prices in force: the administrator's, else the shipped list when the
        currency is that of the list."""
        if self.prices is not None:
            return self.prices
        return SHIPPED if self.currency == SHIPPED_CURRENCY else ()

    @property
    def embedding(self) -> tuple[str, str] | None:
        """The key and model of semantic search, when it is on."""
        if not self.semantic_enabled or not self.embedding_key or not self.embedding_model:
            return None
        return self.embedding_key, self.embedding_model

    @classmethod
    def of(cls, raw: object) -> AiSettings:
        """The settings stored as JSON: a value missing or unreadable keeps its default."""
        if not isinstance(raw, dict):
            return cls()
        read = {name: reader(raw.get(name)) for name, reader in _READERS.items()}
        found = replace(cls(), **{name: value for name, value in read.items() if value is not None})
        key, model = raw.get("embedding_key"), raw.get("embedding_model")
        if isinstance(key, str) and isinstance(model, str) and key.strip() and model.strip():
            found = replace(
                found, embedding_key=key.strip()[:300], embedding_model=model.strip()[:300]
            )
        return found

    def as_json(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "order": list(self.order),
            "owners_custom_urls": self.owners_custom_urls,
            "people_custom_urls": self.people_custom_urls,
            "allowed_networks": list(self.allowed_networks),
            "allowed_models": {p: list(ids) for p, ids in self.allowed_models.items()},
            "default_models": dict(self.default_models),
            "retention_months": self.retention_months,
            "embedding_key": self.embedding_key,
            "embedding_model": self.embedding_model,
            "semantic_enabled": self.semantic_enabled,
            "currency": self.currency,
            "prices": None if self.prices is None else [p.as_json() for p in self.prices],
        }

    def model_allowed(self, provider: str, model: str) -> bool:
        allowed = self.allowed_models.get(provider)
        return allowed is None or model in allowed


def _flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _order(value: object) -> tuple[Level, ...] | None:
    if (
        isinstance(value, list)
        and all(isinstance(level, str) for level in value)
        and sorted(value) == sorted(LEVELS)
    ):
        return tuple(value)
    return None


def _networks(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, list):
        return None
    return tuple(n for n in value if isinstance(n, str))[:MAX_NETWORKS]


def _allowed_models(value: object) -> dict[str, tuple[str, ...]] | None:
    if not isinstance(value, dict):
        return None
    return {
        p: tuple(m for m in ids if isinstance(m, str))
        for p, ids in value.items()
        if p in PROVIDERS and isinstance(ids, list)
    }


def _default_models(value: object) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    return {f: m for f, m in value.items() if f in FEATURES and isinstance(m, str)}


def _months(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 1200:
        return value
    return None


def _currency(value: object) -> str | None:
    if isinstance(value, str) and len(value) == 3 and value.isascii() and value.isalpha():
        return value.upper()
    return None


def _prices(value: object) -> tuple[Price, ...] | None:
    if not isinstance(value, list):
        return None
    found: dict[tuple[str, str], Price] = {}
    for item in value[:MAX_PRICES]:
        price = read_price(item)
        if price is not None:
            found[(price.provider, price.model)] = price
    return tuple(found.values())


# How each setting is read from its JSON value; None keeps the default (#571).
_READERS: Final[dict[str, Callable[[object], Any]]] = {
    "enabled": _flag,
    "order": _order,
    "owners_custom_urls": _flag,
    "people_custom_urls": _flag,
    "allowed_networks": _networks,
    "allowed_models": _allowed_models,
    "default_models": _default_models,
    "semantic_enabled": _flag,
    "retention_months": _months,
    "currency": _currency,
    "prices": _prices,
}
