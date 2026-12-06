"""Instance settings of AI (ADR 0032), stored as JSON: an unknown or missing value takes its
default, so a setting added later needs no migration."""

from dataclasses import dataclass, field, replace
from typing import Any, Final, Literal, get_args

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

    @classmethod
    def of(cls, raw: object) -> AiSettings:
        found = cls()
        if not isinstance(raw, dict):
            return found
        if isinstance(raw.get("enabled"), bool):
            found = replace(found, enabled=raw["enabled"])
        order = raw.get("order")
        if (
            isinstance(order, list)
            and sorted(order) == sorted(LEVELS)
            and all(isinstance(level, str) for level in order)
        ):
            found = replace(found, order=tuple(order))
        for name in ("owners_custom_urls", "people_custom_urls"):
            if isinstance(raw.get(name), bool):
                found = replace(found, **{name: raw[name]})
        networks = raw.get("allowed_networks")
        if isinstance(networks, list):
            found = replace(
                found,
                allowed_networks=tuple(n for n in networks if isinstance(n, str))[:MAX_NETWORKS],
            )
        models = raw.get("allowed_models")
        if isinstance(models, dict):
            found = replace(
                found,
                allowed_models={
                    p: tuple(m for m in ids if isinstance(m, str))
                    for p, ids in models.items()
                    if p in PROVIDERS and isinstance(ids, list)
                },
            )
        defaults = raw.get("default_models")
        if isinstance(defaults, dict):
            found = replace(
                found,
                default_models={
                    f: m for f, m in defaults.items() if f in FEATURES and isinstance(m, str)
                },
            )
        months = raw.get("retention_months")
        if isinstance(months, int) and not isinstance(months, bool) and 0 <= months <= 1200:
            found = replace(found, retention_months=months)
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
        }

    def model_allowed(self, provider: str, model: str) -> bool:
        allowed = self.allowed_models.get(provider)
        return allowed is None or model in allowed
