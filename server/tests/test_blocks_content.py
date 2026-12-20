"""Links written into documents keep only safe schemes (#473)."""

from typing import Any

import pytest
from pycrdt import Doc, XmlFragment

from trameo.blocks import fragment_to_json, write_fragment
from trameo.blocks.content import safe_href


@pytest.mark.parametrize(
    ("href", "kept"),
    [
        ("https://example.org/a", True),
        ("http://example.org", True),
        ("mailto:ana@example.org", True),
        ("tel:+33100000000", True),
        ("/p/0f9c8a5e-6b1d-4c3e-9a2f-1b2c3d4e5f60", True),
        ("#section", True),
        ("Notes/Idées.md", True),
        ("javascript:alert(1)", False),
        ("JavaScript:alert(1)", False),
        (" java\tscript:alert(1)", False),
        ("vbscript:msgbox", False),
        ("data:text/html,<script>", False),
        ("", False),
    ],
)
def test_safe_href(href: str, kept: bool) -> None:
    assert (safe_href(href) is not None) is kept


def _links(doc: dict[str, Any]) -> list[str]:
    found: list[str] = []

    def walk(node: dict[str, Any]) -> None:
        for mark in node.get("marks", []):
            if mark["type"] == "link":
                found.append(mark["attrs"]["href"])
        for child in node.get("content", []):
            walk(child)

    walk(doc)
    return found


def test_unsafe_links_are_dropped_and_their_text_kept() -> None:
    doc: Doc[Any] = Doc()
    fragment = doc.get("content", type=XmlFragment)

    def run(text: str, href: str) -> dict[str, Any]:
        return {"type": "text", "text": text, "marks": [{"type": "link", "attrs": {"href": href}}]}

    write_fragment(
        fragment,
        {
            "type": "doc",
            "content": [
                {
                    "type": "paragraph",
                    "content": [
                        run("ok ", "https://example.org"),
                        run("bad", "javascript:alert(document.cookie)"),
                    ],
                }
            ],
        },
    )
    written = fragment_to_json(fragment)
    assert _links(written) == ["https://example.org"]
    assert "bad" in str(written)
