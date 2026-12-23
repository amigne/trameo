"""What AI usage costs (#76): prices per model, in the instance's currency.

Trameo ships a dated list of public prices, in US dollars; the administrator edits it or
completes it. A model without a price has an unknown cost: its requests are counted in
tokens only. The cost of a request is computed when it is made and stored with it, so a
later change of price does not rewrite the past.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Final

# Currencies are ISO 4217 codes; the shipped list is in US dollars.
SHIPPED_CURRENCY: Final = "USD"
# When the shipped prices were checked against the providers' pages.
SHIPPED_DATE: Final = "2026-12-21"
MAX_PRICES: Final = 500
# Prices are per million tokens, or per image; at most this much.
MAX_PRICE: Final = Decimal(1_000_000)
MILLION: Final = Decimal(1_000_000)
# Costs are kept to this precision.
COST_QUANTUM: Final = Decimal("0.000001")


@dataclass(frozen=True, slots=True)
class Price:
    """The price of a model: per million input and output tokens, per image. None: not
    priced (that part of a request has an unknown cost)."""

    provider: str
    model: str
    input: Decimal | None = None
    output: Decimal | None = None
    image: Decimal | None = None

    def as_json(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "input": _out(self.input),
            "output": _out(self.output),
            "image": _out(self.image),
        }


def _out(value: Decimal | None) -> str | None:
    return None if value is None else format(value.normalize(), "f")


# The shipped list: (provider, model, input, output, image), in SHIPPED_CURRENCY, from
# the providers' pricing pages (standard tier, without batch or cache discounts).
_SHIPPED: Final[tuple[tuple[str, str, str | None, str | None, str | None], ...]] = (
    ("anthropic", "claude-fable-5-2", "8", "40", None),
    ("anthropic", "claude-opus-5-6", "4", "20", None),
    ("anthropic", "claude-opus-5-5", "4", "20", None),
    ("anthropic", "claude-sonnet-5-6", "2", "10", None),
    ("anthropic", "claude-sonnet-5-5", "2", "10", None),
    ("anthropic", "claude-haiku-5-5", "0.10", "0.50", None),
    ("anthropic", "claude-haiku-4-5", "1", "5", None),
    ("openai", "gpt-6.3-astra", "8", "40", None),
    ("openai", "gpt-6.2-sol", "2", "10", None),
    ("openai", "gpt-6.1-terra", "1", "5", None),
    ("openai", "gpt-6-luna", "0.10", "0.50", None),
    ("openai", "gpt-5.4-mini", "0.75", "4.50", None),
    ("openai", "gpt-5.4-nano", "0.20", "1.25", None),
    ("openai", "gpt-image-2", None, None, "0.053"),
    ("openai", "text-embedding-3-small", "0.02", None, None),
    ("openai", "text-embedding-3-large", "0.13", None, None),
    ("gemini", "gemini-3.1-pro-preview", "2", "12", None),
    ("gemini", "gemini-3.8-flash", "0.75", "3.75", None),
    ("gemini", "gemini-3.5-flash-lite", "0.30", "2.50", None),
    ("gemini", "gemini-3.1-flash-lite", "0.25", "1.50", None),
    ("gemini", "gemini-embedding-2", "0.20", None, None),
    ("gemini", "gemini-embedding-001", "0.15", None, None),
    ("mistral", "mistral-large", "0.70", "2.10", None),
    ("mistral", "mistral-small-latest", "0.15", "0.60", None),
    ("mistral", "mistral-embed", "0.10", None, None),
    ("deepseek", "deepseek-flash", "0.30", "1.20", None),
    ("deepseek", "deepseek-v4-pro", "1.32", "3.96", None),
    ("voyage", "voyage-4-large", "0.12", None, None),
    ("voyage", "voyage-4", "0.06", None, None),
    ("voyage", "voyage-4-lite", "0.02", None, None),
    ("voyage", "voyage-3.5", "0.06", None, None),
    ("voyage", "voyage-3.5-lite", "0.02", None, None),
    ("voyage", "voyage-3-large", "0.18", None, None),
)

SHIPPED: Final[tuple[Price, ...]] = tuple(
    Price(
        provider,
        model,
        Decimal(i) if i is not None else None,
        Decimal(o) if o is not None else None,
        Decimal(g) if g is not None else None,
    )
    for provider, model, i, o, g in _SHIPPED
)


def read_price(value: object) -> Price | None:
    """A price stored as JSON, or None when unreadable."""
    if not isinstance(value, Mapping):
        return None
    provider, model = value.get("provider"), value.get("model")
    if not isinstance(provider, str) or not isinstance(model, str):
        return None
    provider, model = provider.strip()[:16], model.strip()[:200]
    if not provider or not model:
        return None
    parts = [_amount(value.get(name)) for name in ("input", "output", "image")]
    if any(part is False for part in parts):
        return None
    i, o, g = (part if isinstance(part, Decimal) else None for part in parts)
    return Price(provider, model, i, o, g)


def _amount(value: object) -> Decimal | bool | None:
    """A price: a non-negative number (or its text) up to MAX_PRICE; None when absent;
    False when unreadable."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return False
    try:
        amount = Decimal(str(value).strip())
    except ArithmeticError:
        return False
    if not amount.is_finite() or amount < 0 or amount > MAX_PRICE:
        return False
    return amount


def find_price(prices: Iterable[Price], provider: str, model: str) -> Price | None:
    """The price of a model: its own, else the longest entry it starts with followed by a
    separator and a digit (a dated or numbered version: `gpt-4o-2024-08-06` → `gpt-4o`). A
    named variant (`gpt-4o-mini`) is a different model and takes no shorter name's price
    (#700): it has an unknown cost until it is priced."""
    best: Price | None = None
    for price in prices:
        if price.provider != provider:
            continue
        if price.model == model:
            return price
        after = len(price.model)
        if (
            model.startswith(price.model)
            and model[after] in "-.:@"
            and model[after + 1 : after + 2].isdigit()
            and (best is None or len(price.model) > len(best.model))
        ):
            best = price
    return best


def cost_of(
    price: Price | None, input_tokens: int, output_tokens: int, images: int = 0
) -> Decimal | None:
    """What a request cost, or None when a part it used has no price."""
    if price is None:
        return None
    total = Decimal(0)
    for count, unit, per in (
        (input_tokens, price.input, MILLION),
        (output_tokens, price.output, MILLION),
        (images, price.image, Decimal(1)),
    ):
        if count <= 0:
            continue
        if unit is None:
            return None
        total += Decimal(count) * unit / per
    return total.quantize(COST_QUANTUM, rounding=ROUND_HALF_UP)
