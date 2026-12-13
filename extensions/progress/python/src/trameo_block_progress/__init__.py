"""Conversion of the "progress bar" block: mirror of `extensions/progress/src`."""

import math
from typing import Any

from trameo_module_api import BlockConverter, BlockModule, MarkdownContext, Node

PROGRESS_TYPE = "progressBar"
SEGMENTS = 10


def clamp_value(value: Any) -> int:
    """Value brought back to an integer between 0 and 100 (same rule as `clampValue`)."""
    if isinstance(value, bool):
        value = int(value)
    try:
        number = float(value) if value != "" else 0.0
    except TypeError, ValueError:
        return 0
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


def to_v2(node: Node) -> dict[str, Any]:
    """Version 2 (#227): the value is stored as an integer between 0 and 100."""
    attrs = dict(node.get("attrs") or {})
    return {**attrs, "value": clamp_value(attrs.get("value"))}


module = BlockModule(
    id="progress",
    name="Progress bar (example)",
    blocks=(
        BlockConverter(PROGRESS_TYPE, to_markdown, plain_text, version=2, migrations={1: to_v2}),
    ),
    api="^1.0",
)
