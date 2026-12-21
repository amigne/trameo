"""Small robustness fixes of the server (#556)."""

import json
import logging
import uuid
from pathlib import Path
from typing import Any

import pytest
from pycrdt import Doc, XmlElement, XmlFragment
from pydantic import ValidationError
from trameo_block_progress import clamp_value

from trameo.blocks import fragment_to_json
from trameo.blocks.content import MAX_DEPTH
from trameo.blocks.core import core_module
from trameo.blocks.registry import BlockConverter, BlockModule, BlockRegistry, MarkdownContext
from trameo.core.config import Settings
from trameo.core.mail import SmtpConfig, message
from trameo.documents.page_links import content_links
from trameo.transfer.affine import Context, Snapshot
from trameo_module_api import Node

PROGRESS = Path(__file__).parents[2] / "extensions" / "progress"


def test_a_subject_with_line_breaks_stays_on_one_line() -> None:
    config = SmtpConfig("smtp.example.org", sender="trameo@example.org")
    mail = message(config, "ana@example.org", "“Plan”\n  changed\r\nby Ana", "Text", None, "A\nB")
    assert mail["Subject"] == "“Plan” changed by Ana"
    assert mail.as_bytes()  # the message can be sent


def test_very_deep_content_is_read_without_recursion_error() -> None:
    doc = Doc()
    fragment = doc.get("content", type=XmlFragment)
    level = fragment.children.append(XmlElement("blockquote"))
    for _ in range(1500):
        level = level.children.append(XmlElement("blockquote"))
    read = fragment_to_json(fragment)
    depth = 0
    node: dict[str, Any] = read
    while node.get("content"):
        node = node["content"][0]
        depth += 1
    assert depth == MAX_DEPTH

    deep: dict[str, Any] = {"type": "doc", "content": []}
    current = deep
    for _ in range(3000):
        child: dict[str, Any] = {"type": "blockquote", "content": []}
        current["content"].append(child)
        current = child
    assert content_links(uuid.uuid4(), deep) == []


def test_an_unreadable_affine_block_is_kept_as_json() -> None:
    context = Context(page=lambda _id: None, file=lambda _a, _b, _c: None)
    blocks: list[Any] = [
        {"flavour": "affine:paragraph", "props": {"text": {"delta": [{"insert": "Before"}]}}},
        {"flavour": "affine:table", "props": "not an object"},
        "not a block",
        {"flavour": "affine:paragraph", "props": {"text": {"delta": [{"insert": "After"}]}}},
    ]
    out = Snapshot(context).blocks(blocks)
    texts = [json.dumps(node) for node in out]
    assert "Before" in texts[0]
    assert "After" in texts[-1]
    assert len(out) == 3
    assert context.imported_blocks == 1
    assert any("could not be read" in warning for warning in context.warnings)
    assert any("unreadable" in warning for warning in context.warnings)


def test_an_invalid_backup_schedule_is_refused() -> None:
    with pytest.raises(ValidationError, match="invalid cron expression"):
        Settings(_env_file=None, backup_cron="every night")  # type: ignore[call-arg]
    assert Settings(_env_file=None, backup_cron="0 2 * * 1").backup_cron == "0 2 * * 1"  # type: ignore[call-arg]


def test_progress_values_as_in_the_browser() -> None:
    cases = json.loads((PROGRESS / "clamp-cases.json").read_text())["cases"]
    assert [clamp_value(value) for value, _ in cases] == [expected for _, expected in cases]
    # Integers past a float: Infinity in JavaScript, so 0, never an OverflowError.
    assert clamp_value(10**400) == 0
    assert clamp_value(-(10**400)) == 0


def test_a_failing_module_converter_costs_only_its_block(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(node: Node, ctx: MarkdownContext) -> str:
        raise ValueError("bug in a module")

    module = BlockModule(
        id="broken",
        name="Broken",
        blocks=(BlockConverter("broken", broken, plain_text=broken),),
    )
    registry = BlockRegistry([core_module, module])
    doc = {
        "type": "doc",
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "Kept"}]},
            {"type": "broken", "attrs": {"x": 1}},
        ],
    }
    with caplog.at_level(logging.WARNING):
        markdown = registry.to_markdown(doc)
    assert markdown.startswith("Kept")
    assert '<!-- trameo:broken {"x":1} -->' in markdown
    assert "not converted" in caplog.text


def test_damaged_shapes_of_an_affine_export_read_as_empty() -> None:
    """#568: inside a readable block, a value that should be an object and is not reads
    as empty, instead of making the whole table unreadable."""
    context = Context(page=lambda _id: None, file=lambda _a, _b, _c: None)
    blocks: list[Any] = [
        {
            "flavour": "affine:table",
            "props": {
                "rows": {"r": {"rowId": "r", "order": "a"}, "bad": "row"},
                "columns": {"c": {"columnId": "c", "order": "a"}},
                "cells": {"r:c": "not a cell"},
            },
        },
    ]
    out = Snapshot(context).blocks(blocks)
    assert out[0]["type"] == "table"
    assert len(out[0]["content"]) == 1  # the row that is an object
    assert context.imported_blocks == 0
