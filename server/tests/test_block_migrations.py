"""Block migrations (#227): the server converts old blocks as migrated, without writing."""

from typing import Any

import pytest

from trameo.blocks import registry as blocks_registry
from trameo.blocks.core import core_module
from trameo.blocks.migrations import migrate_block, migration_problem, stored_version
from trameo.blocks.registry import (
    BlockConverter,
    BlockModule,
    BlockRegistry,
    DuplicateBlockError,
    MarkdownContext,
    installed_modules,
)
from trameo_module_api import Node


def to_percent(node: Node) -> dict[str, Any]:
    attrs = dict(node.get("attrs") or {})
    level = attrs.pop("level", 0)
    return {**attrs, "percent": int(level) * 10}


def gauge_markdown(node: Node, ctx: MarkdownContext) -> str:
    return f"gauge {(node.get('attrs') or {}).get('percent')} %"


GAUGE = BlockConverter("gauge", gauge_markdown, version=3, migrations={1: to_percent})
GAUGES = BlockModule(id="gauges", name="Gauges", blocks=(GAUGE,))


def test_old_blocks_convert_as_migrated() -> None:
    registry = BlockRegistry([core_module, GAUGES])
    doc = {
        "type": "doc",
        "content": [
            {"type": "gauge", "attrs": {"level": 4}},
            {"type": "gauge", "attrs": {"percent": 70, "blockVersion": 2}},
            {"type": "gauge", "attrs": {"percent": 5, "blockVersion": 9}},
        ],
    }
    original = repr(doc)
    assert registry.migrate(doc)["content"][0]["attrs"] == {"percent": 40, "blockVersion": 3}
    assert registry.to_markdown(doc) == (
        'gauge 40 %\n\ngauge 70 %\n\n<!-- trameo:gauge {"blockVersion":9,"percent":5} -->\n'
    )
    # Nothing is written back.
    assert repr(doc) == original


def test_steps_only_change_attributes() -> None:
    node = {"type": "gauge", "attrs": {"level": 1}, "content": [{"type": "text", "text": "x"}]}
    migrated = migrate_block(node, 3, {1: to_percent, 2: lambda n: {**(n.get("attrs") or {})}})
    assert migrated == {
        "type": "gauge",
        "attrs": {"percent": 10, "blockVersion": 3},
        "content": [{"type": "text", "text": "x"}],
    }
    assert migrate_block(node, 1, {}) is node


def test_stored_version() -> None:
    assert stored_version({"type": "x"}) == 1
    assert stored_version({"type": "x", "attrs": {"blockVersion": 2.0}}) == 2
    assert stored_version({"type": "x", "attrs": {"blockVersion": True}}) == 1
    assert stored_version({"type": "x", "attrs": {"blockVersion": "3"}}) == 1


def test_steps_outside_the_versions_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    assert migration_problem(3, {1: to_percent}) is None
    assert migration_problem(2, {2: to_percent}) == (
        "has a migration from version 2, outside 1 to 1"
    )
    broken = BlockModule(
        id="broken",
        name="Broken",
        blocks=(BlockConverter("broken", version=2, migrations={3: to_percent}),),
    )
    with pytest.raises(DuplicateBlockError, match="has a migration from version 3"):
        BlockRegistry([core_module, broken])

    class Entry:
        name = "broken"

        def load(self) -> BlockModule:
            return broken

    monkeypatch.setattr(blocks_registry, "entry_points", lambda group: [Entry()])
    assert [m.id for m in installed_modules()] == ["core"]
