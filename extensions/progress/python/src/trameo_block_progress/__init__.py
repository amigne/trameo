"""Conversion of the "progress bar" block: mirror of `extensions/progress/src`."""

import math
import re
from typing import Any

from trameo_module_api import BlockConverter, BlockModule, HtmlContext, MarkdownContext, Node

PROGRESS_TYPE = "progressBar"
SEGMENTS = 10


_DECIMAL = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_PREFIXED = {"0x": 16, "0o": 8, "0b": 2}


def _number(value: Any) -> float:
    """JavaScript's `Number(value)` for the values a block attribute may hold (#556)."""
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, int | float):
        try:
            return float(value)
        except OverflowError:  # an integer too large for a float: Infinity in JavaScript
            return math.inf if value > 0 else -math.inf
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0.0
        base = _PREFIXED.get(text[:2].lower())
        if base is not None:
            try:
                return float(int(text[2:], base)) if "_" not in text else math.nan
            except ValueError:
                return math.nan
        if text in ("Infinity", "+Infinity"):
            return math.inf
        if text == "-Infinity":
            return -math.inf
        return float(text) if _DECIMAL.fullmatch(text) else math.nan
    if isinstance(value, list):
        # Through its text, as in JavaScript: [] is "", [x] is x, more is not a number.
        if not value:
            return 0.0
        inner = value[0] if len(value) == 1 else []
        if inner is None:
            return 0.0
        if isinstance(inner, str | int | float) and not isinstance(inner, bool):
            return _number(inner)
        return math.nan
    return math.nan


def clamp_value(value: Any) -> int:
    """Value brought back to an integer between 0 and 100 (same rule as `clampValue`, case
    by case: `clamp-cases.json`)."""
    number = _number(value)
    if not math.isfinite(number):
        return 0
    return min(max(math.trunc(number), 0), 100)


def _label(node: Node) -> str:
    label = (node.get("attrs") or {}).get("label")
    return label if isinstance(label, str) else ""


def to_markdown(node: Node, ctx: MarkdownContext) -> str:
    value = clamp_value((node.get("attrs") or {}).get("value"))
    filled = (value + 5) // 10
    bar = "▰" * filled + "▱" * (SEGMENTS - filled)
    label = _label(node)
    return f"{bar} {value} % — {ctx.escape(label)}" if label else f"{bar} {value} %"


def plain_text(node: Node, ctx: MarkdownContext) -> str:
    value = clamp_value((node.get("attrs") or {}).get("value"))
    label = _label(node)
    return f"{label} {value} %" if label else f"{value} %"


def to_html(node: Node, ctx: HtmlContext) -> str:
    value = clamp_value((node.get("attrs") or {}).get("value"))
    label = _label(node)
    name = f"{ctx.escape(label)} " if label else ""
    return f'<p><label>{name}<progress max="100" value="{value}"></progress></label> {value} %</p>'


def to_v2(node: Node) -> dict[str, Any]:
    """Version 2 (#227): the value is stored as an integer between 0 and 100."""
    attrs = dict(node.get("attrs") or {})
    return {**attrs, "value": clamp_value(attrs.get("value"))}


module = BlockModule(
    id="progress",
    name="Progress bar (example)",
    blocks=(
        BlockConverter(
            PROGRESS_TYPE,
            to_markdown,
            plain_text,
            version=2,
            migrations={1: to_v2},
            texts=("label",),
            to_html=to_html,
        ),
    ),
    api="^1.1",
)
