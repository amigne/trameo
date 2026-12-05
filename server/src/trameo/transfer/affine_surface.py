"""AFFiNE whiteboards (Edgeless mode) to Trameo whiteboard elements (ADR 0029).

An AFFiNE document draws on a surface: canvas elements (`affine:surface` props: shapes,
connectors, texts, brush strokes, groups, mind maps) and blocks placed on it (frames, free
texts, images, embeds), plus the notes of the page, each with a position (`xywh`).

They become Excalidraw elements, the format of Trameo whiteboards, written as plain JSON:
the client fills the missing fields (`restoreElements`) and measures the texts again.
Pure functions: the source gives the files and pages it knows.
"""

import json
import math
import re
import zlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from trameo.core.i18n import tr
from trameo.transfer.markdown_in import FileTarget, PageTarget

Element = dict[str, Any]

# Fractional index digits (the `fractional-indexing` alphabet), for the stacking order.
_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_COLOR_NAME = re.compile(
    r"(black|white|grey|gray|red|orange|yellow|green|teal|blue|purple|magenta|pink|transparent)",
    re.IGNORECASE,
)
# Name → (stroke, fill), from the Excalidraw palette.
_PALETTE = {
    "black": ("#1e1e1e", "#343a40"),
    "white": ("#ffffff", "#ffffff"),
    "grey": ("#868e96", "#e9ecef"),
    "red": ("#e03131", "#ffc9c9"),
    "orange": ("#f08c00", "#ffd8a8"),
    "yellow": ("#f59f00", "#ffec99"),
    "green": ("#2f9e44", "#b2f2bb"),
    "teal": ("#0c8599", "#96f2d7"),
    "blue": ("#1971c2", "#a5d8ff"),
    "purple": ("#6741d9", "#d0bfff"),
    "magenta": ("#c2255c", "#fcc2d7"),
    "pink": ("#e64980", "#fcc2d7"),
}
_ARROWHEADS = {
    "Arrow": "arrow",
    "Triangle": "triangle",
    "Circle": "circle",
    "Diamond": "diamond",
}
_BINDABLE = {"rectangle", "ellipse", "diamond", "text", "image", "frame"}
# Excalidraw fonts: 5 Excalifont (hand-written), 6 Nunito, 8 Comic Shanns, 9 Liberation Sans.
_HANDWRITTEN = re.compile(r"kalam|virgil|excalifont", re.IGNORECASE)
_MONOSPACE = re.compile(r"mono|code", re.IGNORECASE)
MAX_NOTE_TEXT = 4_000


def index_key(n: int) -> str:
    """The n-th key of a valid fractional index sequence (`a0`, `a1`… `b00`…)."""
    for head, width in (("a", 1), ("b", 2), ("c", 3), ("d", 4)):
        size = len(_DIGITS) ** width
        if n < size:
            digits = []
            for _ in range(width):
                n, rest = divmod(n, len(_DIGITS))
                digits.append(_DIGITS[rest])
            return head + "".join(reversed(digits))
        n -= size
    raise ValueError("too many elements")


def _seed(text: str) -> int:
    """A stable seed (the hand-drawn look of an element does not change between devices)."""
    return zlib.crc32(text.encode()) & 0x7FFFFFFF or 1


def _xywh(value: Any) -> tuple[float, float, float, float] | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    if (
        isinstance(value, list)
        and len(value) == 4
        and all(isinstance(v, int | float) and math.isfinite(v) for v in value)
    ):
        x, y, w, h = (float(v) for v in value)
        return x, y, max(w, 1.0), max(h, 1.0)
    return None


def _delta(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and isinstance(value.get("delta"), list):
        return [op for op in value["delta"] if isinstance(op, dict)]
    return []


def plain(value: Any) -> str:
    """Plain text of an AFFiNE text (a delta), or of a plain string."""
    if isinstance(value, str):
        return value
    return "".join(str(op.get("insert", "")) for op in _delta(value))


def color(value: Any, *, fill: bool = False) -> str | None:
    """An AFFiNE color (hex, palette variable, or light/dark pair) as a hex color."""
    if isinstance(value, dict):
        value = value.get("normal") or value.get("light") or value.get("dark")
    if not isinstance(value, str) or not value:
        return None
    if re.fullmatch(r"#[0-9a-fA-F]{3,8}", value):
        return value.lower()
    match = _COLOR_NAME.search(value)
    if not match:
        return None
    name = match.group(1).lower()
    if name == "transparent":
        return "transparent"
    stroke, light = _PALETTE["grey" if name == "gray" else name]
    return light if fill else stroke


def _font(value: Any) -> int:
    if isinstance(value, str) and _HANDWRITTEN.search(value):
        return 5
    if isinstance(value, str) and _MONOSPACE.search(value):
        return 8
    return 6


def _number(value: Any, default: float) -> float:
    return float(value) if isinstance(value, int | float) and math.isfinite(value) else default


def _align(value: Any, default: str = "center") -> str:
    return value if value in ("left", "center", "right") else default


@dataclass(slots=True)
class Board:
    """Elements being built, with what connectors and groups need."""

    warn: Callable[[str, str], None]
    elements: list[tuple[str, Element]] = field(default_factory=list)
    # Bounding boxes of the elements that connectors may attach to.
    boxes: dict[str, tuple[float, float, float, float]] = field(default_factory=dict)
    by_id: dict[str, Element] = field(default_factory=dict)

    def add(self, order: str, element: Element) -> Element:
        element.setdefault("version", 1)
        element.setdefault("seed", _seed(element["id"]))
        element.setdefault("angle", 0)
        element.setdefault("opacity", 100)
        element.setdefault("strokeColor", "#1e1e1e")
        element.setdefault("backgroundColor", "transparent")
        element.setdefault("fillStyle", "solid")
        element.setdefault("strokeWidth", 2)
        element.setdefault("strokeStyle", "solid")
        element.setdefault("roughness", 0)
        element.setdefault("groupIds", [])
        element.setdefault("boundElements", [])
        self.elements.append((order, element))
        self.by_id[element["id"]] = element
        return element

    def box(self, element_id: str, xywh: tuple[float, float, float, float]) -> None:
        self.boxes[element_id] = xywh

    def label(
        self,
        container: Element,
        text: str,
        *,
        size: float = 20,
        stroke: str | None = None,
        align: str = "center",
        valign: str = "middle",
        font: int = 6,
    ) -> None:
        """Text inside a shape, a note or on a connector (Excalidraw bound text)."""
        if not text.strip():
            return
        text_id = f"{container['id']}:text"
        container["boundElements"].append({"type": "text", "id": text_id})
        lines = text.split("\n")
        self.add(
            "",  # right above its container (`ordered`)
            {
                "id": text_id,
                "type": "text",
                "x": container.get("x", 0),
                "y": container.get("y", 0),
                "width": max(len(line) for line in lines) * size * 0.55 + 1,
                "height": len(lines) * size * 1.25,
                "text": text,
                "originalText": text,
                "fontSize": size,
                "fontFamily": font,
                "textAlign": align,
                "verticalAlign": valign,
                "containerId": container["id"],
                "strokeColor": stroke or "#1e1e1e",
                "lineHeight": 1.25,
                "autoResize": True,
            },
        )

    def ordered(self) -> list[Element]:
        """Elements in stacking order (frames at the bottom, labels above their container),
        with fresh fractional indexes."""
        containers = [(o, e) for o, e in self.elements if "containerId" not in e]
        labels = {e["containerId"]: e for _, e in self.elements if "containerId" in e}
        containers.sort(key=lambda oe: (oe[1]["type"] != "frame", oe[0]))
        out: list[Element] = []
        for _, element in containers:
            out.append(element)
            label = labels.get(element["id"])
            if label is not None:
                out.append(label)
        for n, element in enumerate(out):
            element["index"] = index_key(n)
        return out


class SurfaceConverter:
    """One AFFiNE document's whiteboard."""

    def __init__(
        self,
        file: Callable[[str, str | None, str | None], FileTarget | None],
        page: Callable[[str], PageTarget | None],
        warn: Callable[[str, str], None],
    ) -> None:
        self.file = file
        self.page = page
        self.board = Board(warn)
        self.warn = warn

    # Canvas elements ----------------------------------------------------------------

    def elements(self, raw: dict[str, Any]) -> None:
        values = [(str(k), v) for k, v in raw.items() if isinstance(v, dict)]
        connectors: list[tuple[str, dict[str, Any]]] = []
        groups: list[tuple[str, dict[str, Any]]] = []
        mindmaps: list[dict[str, Any]] = []
        for element_id, value in values:
            kind = value.get("type")
            order = str(value.get("index") or "")
            if kind == "shape":
                self.shape(element_id, order, value)
            elif kind == "text":
                self.text(element_id, order, value)
            elif kind in ("brush", "highlighter"):
                self.brush(element_id, order, value)
            elif kind == "connector":
                connectors.append((element_id, value))
            elif kind == "group":
                groups.append((element_id, value))
            elif kind == "mindmap":
                mindmaps.append(value)
            else:
                self.warn(
                    tr("Whiteboard element not converted ({kind})", kind=str(kind)), f"el:{kind}"
                )
        # Connectors once the elements they attach to are known.
        for element_id, value in connectors:
            self.connector(element_id, str(value.get("index") or ""), value)
        for value in mindmaps:
            self.mindmap(value)
        self.groups(groups)

    def shape(self, element_id: str, order: str, value: dict[str, Any]) -> None:
        box = _xywh(value.get("xywh"))
        if box is None:
            return
        x, y, w, h = box
        kind = value.get("shapeType")
        stroke = color(value.get("strokeColor")) or "#1e1e1e"
        if value.get("strokeStyle") == "none":
            stroke = "transparent"
        filled = value.get("filled") is not False and value.get("fillColor") is not None
        fill = (color(value.get("fillColor"), fill=True) or "transparent") if filled else None
        common: Element = {
            "id": element_id,
            "x": x,
            "y": y,
            "width": w,
            "height": h,
            "angle": math.radians(_number(value.get("rotate"), 0)),
            "strokeColor": stroke,
            "backgroundColor": fill or "transparent",
            "strokeWidth": max(1.0, _number(value.get("strokeWidth"), 2) / 2),
            "strokeStyle": "dashed" if value.get("strokeStyle") == "dash" else "solid",
            "roughness": 1 if value.get("shapeStyle") == "Scribbled" else 0,
        }
        if kind == "triangle":
            # No triangle in Excalidraw: a closed line, filled, from its top corner.
            element = self.board.add(
                order,
                {
                    **common,
                    "type": "line",
                    "x": x + w / 2,
                    "points": [[0, 0], [w / 2, h], [-w / 2, h], [0, 0]],
                    "polygon": True,
                },
            )
            self.board.box(element_id, box)
        else:
            excalidraw = {"ellipse": "ellipse", "diamond": "diamond"}.get(str(kind), "rectangle")
            element = self.board.add(order, {**common, "type": excalidraw})
            if excalidraw == "rectangle" and _number(value.get("radius"), 0) > 0:
                element["roundness"] = {"type": 3}
            self.board.box(element_id, box)
        text = plain(value.get("text"))
        if text and element["type"] == "line":
            # A triangle holds no text: a text over it.
            self.text(
                f"{element_id}:text",
                f"{order}~",
                {**value, "xywh": [x, y + h / 3, w, h * 2 / 3], "textAlign": "center"},
            )
        elif text:
            self.board.label(
                element,
                text,
                size=_number(value.get("fontSize"), 20),
                stroke=color(value.get("color")),
                align=_align(value.get("textAlign")),
                font=_font(value.get("fontFamily")),
            )

    def text(self, element_id: str, order: str, value: dict[str, Any]) -> None:
        box = _xywh(value.get("xywh"))
        text = plain(value.get("text"))
        if box is None or not text.strip():
            return
        x, y, w, h = box
        size = _number(value.get("fontSize"), 24)
        self.board.add(
            order,
            {
                "id": element_id,
                "type": "text",
                "x": x,
                "y": y,
                "width": w,
                "height": h,
                "angle": math.radians(_number(value.get("rotate"), 0)),
                "text": text,
                "originalText": text,
                "fontSize": size,
                "fontFamily": _font(value.get("fontFamily")),
                "textAlign": _align(value.get("textAlign"), "left"),
                "verticalAlign": "top",
                "strokeColor": color(value.get("color")) or "#1e1e1e",
                "lineHeight": 1.25,
                "autoResize": True,
            },
        )
        self.board.box(element_id, box)

    def brush(self, element_id: str, order: str, value: dict[str, Any]) -> None:
        box = _xywh(value.get("xywh"))
        raw = value.get("points")
        if box is None or not isinstance(raw, list):
            return
        points = [
            [float(p[0]), float(p[1])]
            for p in raw
            if isinstance(p, list)
            and len(p) >= 2
            and all(isinstance(v, int | float) for v in p[:2])
        ]
        if len(points) < 2:
            return
        highlighter = value.get("type") == "highlighter"
        width = _number(value.get("lineWidth"), 4)
        self.board.add(
            order,
            {
                "id": element_id,
                "type": "freedraw",
                "x": box[0],
                "y": box[1],
                "width": box[2],
                "height": box[3],
                "angle": math.radians(_number(value.get("rotate"), 0)),
                "points": points,
                "pressures": [],
                "simulatePressure": True,
                "strokeColor": color(value.get("color")) or "#1e1e1e",
                "strokeWidth": max(1.0, width / 3),
                "opacity": 40 if highlighter else 100,
            },
        )

    def _end(
        self, end: Any, toward: tuple[float, float] | None
    ) -> tuple[tuple[float, float] | None, str | None]:
        """Point of a connector end, and the element it is attached to."""
        if not isinstance(end, dict):
            return None, None
        target = end.get("id")
        position = end.get("position")
        if isinstance(target, str) and target in self.board.boxes:
            x, y, w, h = self.board.boxes[target]
            if (
                isinstance(position, list)
                and len(position) == 2
                and all(isinstance(v, int | float) for v in position)
            ):
                return (x + w * float(position[0]), y + h * float(position[1])), target
            center = (x + w / 2, y + h / 2)
            if toward is None:
                return center, target
            return _edge((x, y, w, h), center, toward), target
        if (
            isinstance(position, list)
            and len(position) == 2
            and all(isinstance(v, int | float) for v in position)
        ):
            return (float(position[0]), float(position[1])), None
        return None, None

    def _center(self, end: Any) -> tuple[float, float] | None:
        point, _ = self._end(end, None)
        return point

    def connector(self, element_id: str, order: str, value: dict[str, Any]) -> None:
        source, target = value.get("source"), value.get("target")
        start, start_id = self._end(source, self._center(target))
        stop, stop_id = self._end(target, self._center(source))
        if start is None or stop is None:
            self.warn(tr("Whiteboard connector without ends: ignored"), "connector")
            return
        dx, dy = stop[0] - start[0], stop[1] - start[1]
        mode = value.get("mode")
        points: list[list[float]]
        if mode == 1 and dx and dy:
            # Orthogonal: across, then down, then across.
            points = [[0, 0], [dx / 2, 0], [dx / 2, dy], [dx, dy]]
        elif mode == 2:
            # Curve: through a point off the middle.
            points = [[0, 0], [dx / 2 - dy * 0.15, dy / 2 + dx * 0.15], [dx, dy]]
        else:
            points = [[0, 0], [dx, dy]]
        stroke = color(value.get("stroke")) or "#1e1e1e"
        element = self.board.add(
            order,
            {
                "id": element_id,
                "type": "arrow",
                "x": start[0],
                "y": start[1],
                "width": abs(dx),
                "height": abs(dy),
                "points": points,
                "strokeColor": stroke,
                "strokeWidth": max(1.0, _number(value.get("strokeWidth"), 2) / 2),
                "strokeStyle": "dashed" if value.get("strokeStyle") == "dash" else "solid",
                "startArrowhead": _ARROWHEADS.get(str(value.get("frontEndpointStyle"))),
                "endArrowhead": _ARROWHEADS.get(str(value.get("rearEndpointStyle", "Arrow"))),
            },
        )
        if mode == 2:
            element["roundness"] = {"type": 2}
        for key, bound in (("startBinding", start_id), ("endBinding", stop_id)):
            other = self.board.by_id.get(bound) if bound else None
            if other is not None and other["type"] in _BINDABLE:
                element[key] = {"elementId": bound, "focus": 0, "gap": 1}
                other["boundElements"].append({"type": "arrow", "id": element_id})
        text = plain(value.get("text"))
        if text:
            style = value.get("labelStyle")
            size = style.get("fontSize") if isinstance(style, dict) else None
            self.board.label(element, text, size=_number(size, 16), stroke=stroke)

    def mindmap(self, value: dict[str, Any]) -> None:
        """A mind map: its nodes are shapes; the lines between them are drawn here."""
        children = value.get("children")
        if not isinstance(children, dict):
            return
        for node_id, info in children.items():
            parent = info.get("parent") if isinstance(info, dict) else None
            if not isinstance(parent, str) or parent not in self.board.boxes:
                continue
            if str(node_id) not in self.board.boxes:
                continue
            self.connector(
                f"{parent}-{node_id}",
                str(self.board.by_id.get(str(node_id), {}).get("index", "")) or "",
                {
                    "source": {"id": parent},
                    "target": {"id": str(node_id)},
                    "mode": 1,
                    "rearEndpointStyle": "None",
                },
            )

    def groups(self, groups: list[tuple[str, dict[str, Any]]]) -> None:
        """Groups: every member (and the members of nested groups) gets the group id,
        innermost first."""
        members = {
            group_id: [str(k) for k in (value.get("children") or {})]
            if isinstance(value.get("children"), dict)
            else []
            for group_id, value in groups
        }

        def leaves(group_id: str, seen: frozenset[str]) -> Iterable[str]:
            for member in members.get(group_id, []):
                if member in members and member not in seen:
                    yield from leaves(member, seen | {member})
                else:
                    yield member

        # Inner groups first: a group nested in another is listed in its children.
        depth: dict[str, int] = {}

        def level(group_id: str, seen: frozenset[str] = frozenset()) -> int:
            if group_id not in depth:
                inner = [m for m in members.get(group_id, []) if m in members and m not in seen]
                depth[group_id] = 1 + max((level(m, seen | {group_id}) for m in inner), default=0)
            return depth[group_id]

        for group_id in sorted(members, key=level):
            for member in leaves(group_id, frozenset({group_id})):
                element = self.board.by_id.get(member)
                if element is None:
                    continue
                element["groupIds"].append(group_id)
                label = self.board.by_id.get(f"{member}:text")
                if label is not None:
                    label["groupIds"].append(group_id)

    # Blocks placed on the canvas ------------------------------------------------------

    def frame(self, block: dict[str, Any]) -> None:
        props = block.get("props") or {}
        box = _xywh(props.get("xywh"))
        if box is None:
            return
        x, y, w, h = box
        self.board.add(
            str(props.get("index") or ""),
            {
                "id": str(block.get("id")),
                "type": "frame",
                "x": x,
                "y": y,
                "width": w,
                "height": h,
                "name": plain(props.get("title")) or None,
                "strokeColor": "#bbb",
                "backgroundColor": "transparent",
                "strokeWidth": 2,
            },
        )
        self.board.box(str(block.get("id")), box)

    def card(self, block: dict[str, Any], text: str, fill: str | None, link: str | None) -> None:
        """A block shown as a box with its text: a note, a free text, a linked page."""
        props = block.get("props") or {}
        box = _xywh(props.get("xywh"))
        if box is None:
            return
        x, y, w, h = box
        element = self.board.add(
            str(props.get("index") or ""),
            {
                "id": str(block.get("id")),
                "type": "rectangle",
                "x": x,
                "y": y,
                "width": w,
                "height": h,
                "strokeColor": "transparent" if fill is None else "#ced4da",
                "backgroundColor": fill or "transparent",
                "roundness": {"type": 3},
                "link": link,
            },
        )
        self.board.box(element["id"], box)
        self.board.label(
            element,
            text[:MAX_NOTE_TEXT],
            size=16,
            align="left",
            valign="top",
        )

    def image(self, block: dict[str, Any]) -> None:
        props = block.get("props") or {}
        box = _xywh(props.get("xywh"))
        target = self.file(str(props.get("sourceId", "")), None, None)
        if box is None:
            return
        if target is None:
            self.warn(tr("Whiteboard image missing from the export: ignored"), "image")
            return
        x, y, w, h = box
        self.board.add(
            str(props.get("index") or ""),
            {
                "id": str(block.get("id")),
                "type": "image",
                "x": x,
                "y": y,
                "width": w,
                "height": h,
                "fileId": str(target.id),
                "status": "saved",
                "scale": [1, 1],
                "strokeColor": "transparent",
            },
        )
        self.board.box(str(block.get("id")), box)

    def placed(self, block: dict[str, Any], text_of: Callable[[list[dict[str, Any]]], str]) -> None:
        """A block child of the surface."""
        flavour = block.get("flavour")
        props = block.get("props") or {}
        if flavour == "affine:frame":
            self.frame(block)
        elif flavour == "affine:edgeless-text":
            self.card(block, text_of(block.get("children") or []), None, None)
        elif flavour == "affine:image":
            self.image(block)
        elif flavour in ("affine:embed-linked-doc", "affine:embed-synced-doc"):
            target = self.page(str(props.get("pageId", "")))
            if target is None:
                return
            self.card(block, f"📄 {target.title}", "#e7f5ff", f"/p/{target.page_id}")
        elif isinstance(props.get("url"), str) and props.get("url"):
            title = props.get("title") if isinstance(props.get("title"), str) else None
            self.card(block, title or props["url"], "#f8f9fa", props["url"])
        else:
            self.warn(
                tr("Whiteboard block not converted ({kind})", kind=str(flavour)), f"bl:{flavour}"
            )

    def note(self, block: dict[str, Any], text: str) -> None:
        props = block.get("props") or {}
        background = color(props.get("background"), fill=True)
        self.card(
            block, text, background if background not in (None, "transparent") else "#ffffff", None
        )

    def result(self) -> list[Element]:
        """The elements, framed elements marked with their frame."""
        elements = self.board.ordered()
        frames = [(e["id"], self.board.boxes[e["id"]]) for e in elements if e["type"] == "frame"]
        for element in elements:
            if element["type"] == "frame" or element.get("containerId"):
                continue
            box = self.board.boxes.get(element["id"])
            if box is None:
                continue
            for frame_id, (fx, fy, fw, fh) in frames:
                x, y, w, h = box
                if fx <= x and fy <= y and x + w <= fx + fw and y + h <= fy + fh:
                    element["frameId"] = frame_id
                    label = self.board.by_id.get(f"{element['id']}:text")
                    if label is not None:
                        label["frameId"] = frame_id
                    break
        return elements


def _edge(
    box: tuple[float, float, float, float],
    center: tuple[float, float],
    toward: tuple[float, float],
) -> tuple[float, float]:
    """Where the line from the center of a box toward a point leaves the box."""
    _, _, w, h = box
    dx, dy = toward[0] - center[0], toward[1] - center[1]
    if dx == 0 and dy == 0:
        return center
    scale = min(
        (w / 2) / abs(dx) if dx else math.inf,
        (h / 2) / abs(dy) if dy else math.inf,
    )
    return center[0] + dx * scale, center[1] + dy * scale
