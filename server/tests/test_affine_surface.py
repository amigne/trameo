"""AFFiNE whiteboards to Trameo whiteboard elements (ADR 0029)."""

import math
from typing import Any
from uuid import UUID

import pytest

from trameo.transfer.affine_surface import SurfaceConverter, color, index_key
from trameo.transfer.markdown_in import FileTarget, PageTarget

IMAGE = UUID("0b6c6c3e-2f0f-4c66-9a38-3f6c1f0f9d11")
PAGE = UUID("7d4f2a1e-3c5b-4a69-8e70-1a2b3c4d5e6f")


def text(value: str) -> dict[str, Any]:
    return {"$blocksuite:internal:text$": True, "delta": [{"insert": value}]}


def converter(warnings: list[str] | None = None) -> SurfaceConverter:
    def file(source: str, _name: str | None, _mime: str | None) -> FileTarget | None:
        return FileTarget(IMAGE, "photo.png", "image/png", 10) if source == "img" else None

    def page(page_id: str) -> PageTarget | None:
        return PageTarget(PAGE, "Plan") if page_id == "doc" else None

    found = warnings if warnings is not None else []
    return SurfaceConverter(file, page, lambda message, _once: found.append(message))


def by_id(elements: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {e["id"]: e for e in elements}


def test_index_keys_are_increasing() -> None:
    keys = [index_key(n) for n in range(0, 4000, 7)]
    assert keys[0] == "a0"
    assert keys == sorted(keys)
    assert index_key(62) == "b00"


def test_colors() -> None:
    assert color("#FFAA00") == "#ffaa00"
    assert color("--affine-palette-shape-yellow", fill=True) == "#ffec99"
    assert color("--affine-palette-line-blue") == "#1971c2"
    assert color({"normal": "--affine-palette-line-red"}) == "#e03131"
    assert color("--affine-palette-transparent") == "transparent"
    assert color(None) is None


def test_shapes_texts_and_bound_connectors() -> None:
    c = converter()
    c.elements(
        {
            "a": {
                "type": "shape",
                "index": "a0",
                "xywh": "[0,0,100,50]",
                "shapeType": "rect",
                "radius": 0.1,
                "filled": True,
                "fillColor": "--affine-palette-shape-green",
                "strokeColor": "--affine-palette-line-green",
                "text": text("Start"),
            },
            "b": {
                "type": "shape",
                "index": "a1",
                "xywh": [300, 0, 100, 50],
                "shapeType": "ellipse",
                "rotate": 90,
            },
            "c": {
                "type": "connector",
                "index": "a2",
                "source": {"id": "a"},
                "target": {"id": "b"},
                "mode": 0,
                "rearEndpointStyle": "Arrow",
                "text": text("next"),
            },
            "t": {"type": "text", "index": "a3", "xywh": "[0,100,80,30]", "text": text("Note")},
        }
    )
    elements = c.result()
    found = by_id(elements)
    assert [e["id"] for e in elements] == ["a", "a:text", "b", "c", "c:text", "t"]
    assert [e["index"] for e in elements] == sorted(e["index"] for e in elements)
    a, b, arrow = found["a"], found["b"], found["c"]
    assert (a["type"], a["roundness"], a["backgroundColor"]) == (
        "rectangle",
        {"type": 3},
        "#b2f2bb",
    )
    assert found["a:text"]["containerId"] == "a"
    assert {"type": "text", "id": "a:text"} in a["boundElements"]
    assert b["type"] == "ellipse"
    assert b["angle"] == pytest.approx(math.pi / 2)
    # The arrow leaves the right edge of a and stops at the left edge of b.
    assert (arrow["x"], arrow["y"]) == (100, 25)
    assert arrow["points"] == [[0, 0], [200, 0]]
    assert arrow["startBinding"]["elementId"] == "a"
    assert arrow["endBinding"]["elementId"] == "b"
    assert (arrow["startArrowhead"], arrow["endArrowhead"]) == (None, "arrow")
    assert {"type": "arrow", "id": "c"} in b["boundElements"]
    assert found["c:text"]["text"] == "next"
    assert found["t"]["text"] == "Note"


def test_triangles_strokes_groups_and_mind_maps() -> None:
    warnings: list[str] = []
    c = converter(warnings)
    c.elements(
        {
            "tri": {
                "type": "shape",
                "index": "a0",
                "xywh": "[0,0,100,80]",
                "shapeType": "triangle",
                "text": text("Top"),
            },
            "pen": {
                "type": "brush",
                "index": "a1",
                "xywh": "[10,10,50,20]",
                "points": [[0, 0, 0.5], [50, 20, 0.5]],
                "lineWidth": 6,
                "color": "--affine-palette-line-red",
            },
            "g": {"type": "group", "children": {"tri": True, "pen": True}},
            "root": {"type": "shape", "index": "a2", "xywh": "[0,200,80,40]", "text": text("Root")},
            "leaf": {"type": "shape", "index": "a3", "xywh": "[200,260,80,40]"},
            "m": {"type": "mindmap", "children": {"root": {}, "leaf": {"parent": "root"}}},
            "odd": {"type": "latex", "index": "a4"},
        }
    )
    found = by_id(c.result())
    assert found["tri"]["type"] == "line"
    assert found["tri"]["points"][0] == found["tri"]["points"][-1]
    assert found["tri:text"]["text"] == "Top"
    assert "containerId" not in found["tri:text"]
    pen = found["pen"]
    assert (pen["type"], pen["strokeColor"], pen["strokeWidth"]) == ("freedraw", "#e03131", 2)
    assert pen["points"] == [[0, 0], [50, 20]]
    assert found["tri"]["groupIds"] == ["g"]
    assert pen["groupIds"] == ["g"]
    link = found["root-leaf"]
    assert link["type"] == "arrow"
    assert link["endArrowhead"] is None
    assert link["startBinding"]["elementId"] == "root"
    assert any("latex" in w for w in warnings)


def test_blocks_on_the_canvas() -> None:
    c = converter()
    c.placed(
        {
            "id": "f",
            "flavour": "affine:frame",
            "props": {"xywh": "[0,0,500,500]", "title": text("Sprint"), "index": "a5"},
        },
        lambda _: "",
    )
    c.placed(
        {
            "id": "i",
            "flavour": "affine:image",
            "props": {"xywh": "[10,10,64,64]", "sourceId": "img"},
        },
        lambda _: "",
    )
    c.placed(
        {
            "id": "l",
            "flavour": "affine:embed-linked-doc",
            "props": {"xywh": "[600,0,200,60]", "pageId": "doc"},
        },
        lambda _: "",
    )
    c.note(
        {
            "id": "n",
            "flavour": "affine:note",
            "props": {"xywh": "[20,100,200,80]", "background": "--affine-note-background-yellow"},
        },
        "line one\nline two",
    )
    elements = c.result()
    found = by_id(elements)
    # Frames at the bottom; what lies inside belongs to them.
    assert elements[0]["id"] == "f"
    assert found["f"]["name"] == "Sprint"
    assert found["i"]["fileId"] == str(IMAGE)
    assert found["i"]["frameId"] == "f"
    assert found["n"]["frameId"] == "f"
    assert found["n:text"]["frameId"] == "f"
    assert found["n"]["backgroundColor"] == "#ffec99"
    assert found["n:text"]["text"] == "line one\nline two"
    assert found["l"]["link"] == f"/p/{PAGE}"
    assert "frameId" not in found["l"]
