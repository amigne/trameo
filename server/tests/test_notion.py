"""Import through the Notion API (ADR 0010, 8c-3), against a simulated Notion."""

import asyncio
import json
import re
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from pycrdt import Map, XmlFragment

from tests.conftest import Account
from tests.test_import import PNG, _wait
from trameo.blocks import fragment_to_json
from trameo.core.network import BlockedAddress
from trameo.core.planned import Cover, PlannedValue
from trameo.documents import read_tags, read_tree
from trameo.documents.linked import load_linked
from trameo.documents.properties import page_values, read_properties
from trameo.transfer import notion as notion_module
from trameo.transfer.notion import (
    MAX_FILE_REDIRECTS,
    NOTION_VERSION,
    TRAMEO_ICONS,
    NotionClient,
    NotionDenied,
    NotionReader,
    notion_icon,
    planned_property,
    property_value,
    trameo_icon_name,
)
from trameo.transfer.notion import _Missing as _Missing

TOKEN = "ntn_jeton_de_test"  # noqa: S105 (faux jeton)


def nid() -> str:
    return str(uuid.uuid4())


def rt(text: str, **annotations: Any) -> dict[str, Any]:
    link = annotations.pop("link", None)
    return {
        "type": "text",
        "text": {"content": text, "link": {"url": link} if link else None},
        "annotations": {"color": "default", **annotations},
        "plain_text": text,
        "href": link,
    }


def block(
    kind: str, body: dict[str, Any] | None = None, *, children: bool = False
) -> dict[str, Any]:
    return {
        "object": "block",
        "id": nid(),
        "type": kind,
        "has_children": children,
        "in_trash": False,
        kind: body or {},
    }


def text_block(
    kind: str, *runs: dict[str, Any], children: bool = False, **extra: Any
) -> dict[str, Any]:
    return block(kind, {"rich_text": list(runs), "color": "default", **extra}, children=children)


def page(
    page_id: str,
    title: str,
    parent: dict[str, Any],
    *,
    icon: str | None = None,
    properties: dict[str, Any] | None = None,
    title_name: str = "title",
) -> dict[str, Any]:
    return {
        "object": "page",
        "id": page_id,
        "created_time": "2025-03-04T10:00:00.000Z",
        "in_trash": False,
        "icon": {"type": "emoji", "emoji": icon} if icon else None,
        "parent": parent,
        "properties": {
            title_name: {"id": "title", "type": "title", "title": [rt(title)]},
            **(properties or {}),
        },
    }


class FakeNotion:
    """A minimal Notion workspace: pages, blocks, a database and its rows, files."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.file_requests: list[httpx.Request] = []
        self.throttled = False
        self.home = nid()
        self.sub = nid()
        self.database = nid()
        self.source = nid()
        self.row1 = nid()
        self.row2 = nid()
        self.trashed = nid()
        self.other = nid()
        column_list = block("column_list", children=True)
        column_a = block("column", {"width_ratio": 0.6}, children=True)
        column_b = block("column", {"width_ratio": 0.4}, children=True)
        # Meeting notes: one has only notes (converted), the other a transcript.
        notes = text_block("paragraph", children=True)
        transcript = text_block("paragraph", children=True)
        meeting = block(
            "meeting_notes",
            {
                "is_full_page": False,
                "title": [rt("Séance IS-IT")],
                "status": "transcription_not_started",
                "children": {
                    "notes_block_id": notes["id"],
                    "transcript_block_id": transcript["id"],
                },
            },
            children=True,
        )
        notes2 = text_block("paragraph", children=True)
        transcript2 = text_block("paragraph", children=True)
        recorded = block(
            "meeting_notes",
            {
                "status": "notes_ready",
                "children": {
                    "notes_block_id": notes2["id"],
                    "transcript_block_id": transcript2["id"],
                },
            },
            children=True,
        )
        sub_block = block("child_page", {"title": "Sous-page"})
        sub_block["id"] = self.sub
        db_block = block("child_database", {"title": "Tâches"})
        db_block["id"] = self.database
        toggle = text_block("toggle", rt("Détails"), children=True)
        template_button = text_block("template", rt("Compte rendu"), children=True)
        tabs = block("tab", {}, children=True)
        pane_a = text_block(
            "paragraph", rt("Plan"), children=True, icon={"type": "emoji", "emoji": "🗺️"}
        )
        pane_b = text_block("paragraph", children=True)
        toggle_heading = text_block(
            "heading_2", rt("Section repliable"), children=True, is_toggleable=True
        )
        callout = block(
            "callout",
            {
                "rich_text": [rt("Astuce importante")],
                "icon": {"type": "emoji", "emoji": "💡"},
                "color": "gray_background",
            },
            children=True,
        )
        bullet = text_block("bulleted_list_item", rt("Premier"), children=True)
        table = block("table", {"table_width": 2, "has_column_header": True}, children=True)
        image = block(
            "image",
            {
                "type": "file",
                "file": {"url": "https://fichiers.example/s3/photo.png?signature=1"},
                "caption": [rt("Une photo")],
            },
        )
        synced = block("synced_block", {"synced_from": None}, children=True)
        self.blocks: dict[str, list[dict[str, Any]]] = {
            self.home: [
                text_block("heading_1", rt("Bienvenue")),
                text_block(
                    "paragraph",
                    rt("gras", bold=True),
                    rt(" rouge", color="red"),
                    rt(" fond", color="yellow_background"),
                    rt(" lien", link="https://example.org"),
                    rt(" interne", link=f"/{self.sub.replace('-', '')}"),
                    {
                        "type": "mention",
                        "mention": {"type": "page", "page": {"id": self.sub}},
                        "annotations": {"color": "default"},
                        "plain_text": "Sous-page",
                        "href": None,
                    },
                    {
                        "type": "mention",
                        "mention": {"type": "user", "user": {"id": nid(), "name": "Ada"}},
                        "annotations": {"color": "default"},
                        "plain_text": "@Ada",
                        "href": None,
                    },
                    {
                        "type": "mention",
                        "mention": {
                            "type": "date",
                            "date": {
                                "start": "2026-09-03T14:00:00.000+02:00",
                                "end": None,
                                "time_zone": None,
                            },
                        },
                        "annotations": {"color": "default"},
                        "plain_text": "3 septembre 2026 14:00",
                        "href": None,
                    },
                    {
                        "type": "mention",
                        "mention": {
                            "type": "date",
                            "date": {"start": "2026-12-21", "end": "2027-01-04"},
                        },
                        "annotations": {"color": "default"},
                        "plain_text": "21 décembre 2026 → 4 janvier 2027",
                        "href": None,
                    },
                    {
                        "type": "equation",
                        "equation": {"expression": "e=mc^2"},
                        "annotations": {"color": "default"},
                        "plain_text": "e=mc^2",
                        "href": None,
                    },
                ),
                bullet,
                text_block("bulleted_list_item", rt("Second")),
                text_block("numbered_list_item", rt("Un"), list_start_index=3),
                text_block("to_do", rt("Fait"), checked=True),
                text_block("to_do", rt("À faire"), checked=False),
                toggle,
                template_button,
                tabs,
                toggle_heading,
                callout,
                block(
                    "code",
                    {
                        "rich_text": [rt("print('ok')")],
                        "language": "python",
                        "caption": [rt("Exemple")],
                    },
                ),
                block("divider"),
                block("equation", {"expression": "a^2+b^2=c^2"}),
                image,
                block(
                    "file",
                    {
                        "type": "external",
                        "external": {"url": "https://ailleurs.example/doc.txt"},
                        "name": "doc.txt",
                        "caption": [],
                    },
                ),
                table,
                column_list,
                db_block,
                synced,
                block("table_of_contents", {"color": "default"}),
                block("unsupported", {"block_type": "form"}),
                block("unsupported", {"block_type": "button"}),
                meeting,
                recorded,
                block("bookmark", {"url": "https://example.com", "caption": []}),
                block("link_to_page", {"type": "page_id", "page_id": self.other}),
            ],
            bullet["id"]: [text_block("paragraph", rt("Imbriqué"))],
            toggle["id"]: [text_block("paragraph", rt("Caché"))],
            template_button["id"]: [text_block("paragraph", rt("Ordre du jour"))],
            tabs["id"]: [pane_a, pane_b],
            pane_a["id"]: [text_block("paragraph", rt("Contenu A"))],
            pane_b["id"]: [text_block("paragraph", rt("Contenu B"))],
            toggle_heading["id"]: [text_block("paragraph", rt("Sous la section"))],
            callout["id"]: [text_block("paragraph", rt("Suite de l'encadré"))],
            table["id"]: [
                block("table_row", {"cells": [[rt("A")], [rt("B")]]}),
                block("table_row", {"cells": [[rt("1")], [rt("2", bold=True)]]}),
            ],
            column_list["id"]: [column_a, column_b],
            meeting["id"]: [notes, transcript],
            notes["id"]: [
                text_block("heading_2", rt("Ordre du jour")),
                text_block("bulleted_list_item", rt("Intervention")),
                text_block("paragraph"),
            ],
            transcript["id"]: [text_block("paragraph")],
            recorded["id"]: [notes2, transcript2],
            notes2["id"]: [text_block("paragraph", rt("Mes notes"))],
            transcript2["id"]: [text_block("paragraph", rt("Bonjour à tous."))],
            column_a["id"]: [text_block("paragraph", rt("Colonne A")), sub_block],
            column_b["id"]: [text_block("paragraph", rt("Colonne B"))],
            synced["id"]: [text_block("paragraph", rt("Contenu synchronisé"))],
            self.sub: [text_block("paragraph", rt(f"Ligne {n}")) for n in range(150)],
            self.row1: [text_block("paragraph", rt("Contenu de la tâche"))],
            self.row2: [],
            self.other: [
                text_block("paragraph", rt("Autre page")),
                # A copy of the synced block of the home page (ADR 0028).
                block(
                    "synced_block",
                    {"synced_from": {"type": "block_id", "block_id": synced["id"]}},
                ),
            ],
        }
        properties: dict[str, Any] = {
            "Statut": {
                "id": "st",
                "type": "status",
                "status": {
                    "options": [
                        {"name": "À faire", "color": "gray"},
                        {"name": "En cours", "color": "blue"},
                        {"name": "Fini", "color": "green"},
                    ]
                },
            },
            "Note": {"id": "nt", "type": "number", "number": {"format": "euro"}},
            "Tags": {"id": "tg", "type": "multi_select", "multi_select": {}},
            "Échéance": {"id": "ec", "type": "date", "date": {}},
            "Fait": {"id": "ft", "type": "checkbox", "checkbox": {}},
            "Liée": {"id": "rl", "type": "relation", "relation": {}},
        }
        self.source_obj: dict[str, Any] = {
            "object": "data_source",
            "id": self.source,
            "title": [rt("Tâches")],
            "parent": {"type": "database_id", "database_id": self.database},
            "properties": {
                "Nom": {"id": "title", "type": "title", "title": {}},
                **properties,
            },
        }
        row_parent = {
            "type": "data_source_id",
            "data_source_id": self.source,
            "database_id": self.database,
        }

        def row(
            row_id: str, title: str, status: str, tags: list[str], done: bool
        ) -> dict[str, Any]:
            return page(
                row_id,
                title,
                row_parent,
                title_name="Nom",
                properties={
                    "Statut": {"type": "status", "status": {"name": status}},
                    "Tags": {
                        "type": "multi_select",
                        "multi_select": [{"name": t} for t in tags],
                    },
                    "Échéance": {"type": "date", "date": {"start": "2026-12-15", "end": None}},
                    "Fait": {"type": "checkbox", "checkbox": done},
                    "Liée": {"type": "relation", "relation": [{"id": self.sub}]},
                },
            )

        self.rows = [
            row(self.row1, "Écrire", "En cours", ["projet", "urgent"], False),
            row(self.row2, "Publier", "À faire", [], True),
        ]
        self.pages = [
            page(self.home, "Accueil", {"type": "workspace", "workspace": True}, icon="📘"),
            page(self.sub, "Sous-page", {"type": "block_id", "block_id": column_a["id"]}),
            page(self.other, "Autre", {"type": "workspace", "workspace": True}),
            {
                **page(self.trashed, "Jetée", {"type": "workspace", "workspace": True}),
                "in_trash": True,
            },
            self.rows[0],
        ]
        # Covers (#15): a Notion-hosted file, a Notion gallery image, an external image.
        self.pages[0]["cover"] = {
            "type": "file",
            "file": {"url": "https://fichiers.example/couverture.png?sig=1"},
        }
        self.pages[2]["cover"] = {
            "type": "external",
            "external": {"url": "https://www.notion.so/images/page-cover/gradients_2.png"},
        }
        self.pages[1]["cover"] = {
            "type": "external",
            "external": {"url": "https://images.example/montagne.jpg"},
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.notion.so":
            # Gallery covers: public images, never sent the token.
            assert "authorization" not in request.headers
            self.file_requests.append(request)
            return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
        if request.url.host == "fichiers.example":
            self.file_requests.append(request)
            return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
        assert request.url.host == "api.notion.com"
        assert request.headers["authorization"] == f"Bearer {TOKEN}" or request.url.path.endswith(
            "/users/me"
        )
        assert request.headers["notion-version"] == NOTION_VERSION
        path = request.url.path.removeprefix("/v1/")
        self.calls.append(f"{request.method} {path}")
        if request.headers["authorization"] != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"object": "error", "code": "unauthorized"})
        if path == "search" and not self.throttled:
            self.throttled = True
            return httpx.Response(
                429,
                headers={"retry-after": "0"},
                json={"code": "rate_limited", "additional_data": {"retry_after": "0"}},
            )
        if path == "users/me":
            return httpx.Response(200, json={"bot": {"workspace_name": "Mon Notion"}})
        if path == "search":
            body = json.loads(request.content)
            results = [*self.pages, self.source_obj]
            return _paged(results, body.get("start_cursor"), 3)
        if path == f"databases/{self.database}":
            return httpx.Response(
                200,
                json={
                    "object": "database",
                    "id": self.database,
                    "title": [rt("Tâches")],
                    "description": [rt("Suivi des tâches")],
                    "icon": {"type": "icon", "icon": {"name": "checkmark", "color": "green"}},
                    "parent": {"type": "page_id", "page_id": self.home},
                    "data_sources": [{"id": self.source, "name": "Tâches"}],
                },
            )
        if path == f"data_sources/{self.source}":
            return httpx.Response(200, json=self.source_obj)
        if path == f"data_sources/{self.source}/query":
            return _paged(self.rows, json.loads(request.content).get("start_cursor"), 1)
        if path.startswith("blocks/") and path.endswith("/children"):
            block_id = path.split("/")[1]
            if block_id not in self.blocks:
                return httpx.Response(404, json={"code": "object_not_found"})
            return _paged(self.blocks[block_id], request.url.params.get("start_cursor"), 100)
        return httpx.Response(404, json={"code": "object_not_found"})


def _paged(items: list[dict[str, Any]], cursor: str | None, size: int) -> httpx.Response:
    start = int(cursor) if cursor else 0
    end = start + size
    more = end < len(items)
    return httpx.Response(
        200,
        json={
            "object": "list",
            "results": items[start:end],
            "has_more": more,
            "next_cursor": str(end) if more else None,
        },
    )


def _find(node: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    found = [node] if node.get("type") == kind else []
    for child in node.get("content") or []:
        found.extend(_find(child, kind))
    return found


async def _read(tmp_path: Path, fake: FakeNotion) -> Any:
    client = NotionClient(TOKEN, transport=httpx.MockTransport(fake.handler))
    try:
        return await NotionReader(client, tmp_path, max_file=None).read()
    finally:
        await client.close()


async def test_reading_a_notion_workspace(tmp_path: Path) -> None:
    fake = FakeNotion()
    plan, name = await _read(tmp_path, fake)
    assert name == "Mon Notion"
    items = {i.title: i for i in plan.items}
    assert "Jetée" not in items
    # Tree: subpage placed by the content (in a column), database under its page,
    # rows under the database, in the database's order.
    home, sub, base = items["Accueil"], items["Sous-page"], items["Tâches"]
    assert home.parent_id is None
    assert home.icon == "📘"
    assert sub.parent_id == home.id
    assert base.parent_id == home.id
    assert base.icon == "icon:check:green"
    assert [i.title for i in plan.items if i.parent_id == base.id] == ["Écrire", "Publier"]
    assert items["Autre"].parent_id is None
    # A Notion template button becomes a Trameo template (#19), linked from the page.
    template = items["Compte rendu"]
    assert template.template
    assert template.content is not None
    assert template.content["content"][0]["content"][0]["text"] == "Ordre du jour"
    assert f'"pageId": "{template.id}"' in json.dumps(home.content)
    assert home.created_ms is not None

    doc = home.content
    assert doc is not None
    kinds = [n["type"] for n in doc["content"]]
    assert kinds[:2] == ["heading", "paragraph"]
    paragraph = doc["content"][1]["content"]
    marks = {n.get("text"): [m["type"] for m in n.get("marks", [])] for n in paragraph}
    assert marks["gras"] == ["bold"]
    assert {"type": "textColor", "attrs": {"color": "red"}} in paragraph[1]["marks"]
    assert {"type": "highlight", "attrs": {"color": "yellow"}} in paragraph[2]["marks"]
    assert paragraph[3]["marks"][0] == {"type": "link", "attrs": {"href": "https://example.org"}}
    links = [n for n in paragraph if n["type"] == "pageLink"]
    assert [link["attrs"]["pageId"] for link in links] == [str(sub.id), str(sub.id)]
    assert links[0]["attrs"]["label"] == "interne"
    mention = next(n for n in paragraph if n["type"] == "mention")
    assert mention["attrs"] == {"label": "Ada", "origin": "Notion"}
    dates = [n["attrs"] for n in paragraph if n["type"] == "date"]
    assert dates == [
        {"start": "2026-09-03T12:00Z"},
        {"start": "2026-12-21", "end": "2027-01-04"},
    ]
    assert any(n["type"] == "mathInline" for n in paragraph)

    bullet = next(n for n in doc["content"] if n["type"] == "bulletList")
    assert len(bullet["content"]) == 2
    assert bullet["content"][0]["content"][1]["content"][0]["text"] == "Imbriqué"
    ordered = next(n for n in doc["content"] if n["type"] == "orderedList")
    assert ordered["attrs"]["start"] == 3
    tasks = next(n for n in doc["content"] if n["type"] == "taskList")
    assert [t["attrs"]["checked"] for t in tasks["content"]] == [True, False]
    details = [n for n in doc["content"] if n["type"] == "details"]
    assert len(details) == 2
    assert details[1]["content"][0]["content"][0]["marks"] == [{"type": "bold"}]
    callout = next(n for n in doc["content"] if n["type"] == "callout")
    assert callout["attrs"] == {"tone": "info", "icon": "💡"}
    assert len(callout["content"]) == 2
    code = next(n for n in doc["content"] if n["type"] == "codeBlock")
    assert code["attrs"]["language"] == "python"
    assert _find(doc, "mathBlock")[0]["attrs"]["latex"] == "a^2+b^2=c^2"
    table = _find(doc, "table")[0]
    assert [c["type"] for c in table["content"][0]["content"]] == ["tableHeader"] * 2
    texts = json.dumps(doc, ensure_ascii=False)
    assert "https://example.com" in texts
    # The synced block and its copy in another page show one synced content (ADR 0028).
    assert len(plan.synced) == 1
    shared = plan.synced[0]
    assert "Contenu synchronisé" in json.dumps(shared.content, ensure_ascii=False)
    assert _find(doc, "syncedBlock") == [
        {"type": "syncedBlock", "attrs": {"syncId": str(shared.id)}}
    ]
    other = items["Autre"].content
    assert other is not None
    assert _find(other, "syncedBlock") == _find(doc, "syncedBlock")
    # Columns kept, with their width; the subpage placed in a column stays there.
    tabs = _find(doc, "tabs")[0]
    assert [t.get("attrs") for t in tabs["content"]] == [{"title": "Plan", "icon": "🗺️"}, None]
    assert tabs["content"][1]["content"][0]["content"][0]["text"] == "Contenu B"
    columns = _find(doc, "columns")[0]
    assert [c.get("attrs") for c in columns["content"]] == [{"width": 1.2}, {"width": 0.8}]
    assert _find(columns["content"][0], "text")[0]["text"] == "Colonne A"
    assert _find(columns["content"][0], "pageLink")[0]["attrs"]["pageId"] == str(sub.id)
    assert _find(columns["content"][1], "text")[0]["text"] == "Colonne B"
    assert len(_find(doc, "tableOfContents")) == 1

    # Files: the file hosted by Notion is downloaded, without the token.
    # The image block, plus two covers (#15).
    assert sorted(f.name for f in plan.files) == ["couverture.png", "gradients_2.png", "photo.png"]
    file = next(f for f in plan.files if f.name == "photo.png")

    assert file.media_type == "image/png"
    assert file.read() == PNG
    assert all("authorization" not in r.headers for r in fake.file_requests)
    image = _find(doc, "image")[0]
    assert image["attrs"]["fileId"] == str(file.id)
    assert image["content"][0]["text"] == "Une photo"
    external = [n for n in _find(doc, "text") if n.get("text") == "doc.txt"]
    assert external[0]["marks"][0]["attrs"]["href"] == "https://ailleurs.example/doc.txt"

    # Block unreadable through the API: kept and reported; button removed and reported.
    assert [b["attrs"]["label"] for b in _find(doc, "importedBlock")] == [
        "Notion block “form”",
        "Notion meeting notes",
    ]
    # Meeting notes without a transcript: an editable callout, without the empty paragraph.
    meeting = next(c for c in _find(doc, "callout") if c["attrs"].get("title") == "Séance IS-IT")
    assert meeting["attrs"]["icon"] == "icon:calendar"
    assert [n["type"] for n in meeting["content"]] == ["heading", "bulletList"]
    assert any("meeting notes" in w for w in plan.warnings)
    assert any("form" in w for w in plan.warnings)
    assert any("buttons" in w for w in plan.warnings)
    # The "form" block and the transcribed meeting; row properties are real properties.
    assert plan.imported_blocks == 2

    # Long subpage: the 150 blocks, over two paginated calls.
    assert sub.content is not None
    assert len(sub.content["content"]) == 150

    # Database (ADR 0016): a database item with the columns of its schema, in order,
    # including an empty one (Note); tag-like multi-selects are workspace tags.
    assert base.kind == "database"
    assert base.content is None
    # The database block of the home page shows it (#17, slice 5).
    shown = _find(home.content, "databaseView")
    assert [n["attrs"]["databaseId"] for n in shown] == [str(base.id)]
    assert [(c.name, c.type) for c in base.columns] == [
        ("Statut", "select"),
        ("Note", "number"),
        ("Échéance", "date"),
        ("Fait", "checkbox"),
        ("Liée", "text"),
    ]
    assert base.columns[0].options == (("À faire", "gray"), ("En cours", "blue"), ("Fini", "green"))
    assert base.columns[1].number_format == "EUR"
    assert base.description == "Suivi des tâches"

    # Row: tags kept as tags, the other columns become page properties (ADR 0014).
    row = items["Écrire"]
    assert row.tags == ["projet", "urgent"]
    assert row.content is not None
    assert all(n["type"] != "importedBlock" for n in row.content["content"])
    assert [(p.name, p.type, p.value) for p in row.properties] == [
        ("Statut", "select", "En cours"),
        ("Échéance", "date", {"start": "2026-12-15"}),
        ("Fait", "checkbox", False),
        ("Liée", "text", "Sous-page"),
    ]
    assert items["Publier"].properties[2].value is True

    # The rate limit was respected (429 then retry).
    assert fake.throttled


async def test_an_address_that_cannot_be_read_stays_a_link(tmp_path: Path) -> None:
    fake = FakeNotion()
    page = fake.blocks[fake.sub]
    page.insert(0, text_block("paragraph", rt("share", link="http://[server]/share")))
    page.insert(1, block("file", {"type": "file", "file": {"url": "http://[server]/f"}}))
    plan, _ = await _read(tmp_path, fake)
    sub = next(i for i in plan.items if i.title == "Sous-page")
    assert sub.content["content"][0]["content"] == [
        {
            "type": "text",
            "text": "share",
            "marks": [{"type": "link", "attrs": {"href": "http://[server]/share"}}],
        }
    ]


async def test_token_refused(tmp_path: Path) -> None:
    fake = FakeNotion()
    client = NotionClient("mauvais", transport=httpx.MockTransport(fake.handler))
    try:
        from trameo.transfer.notion import NotionDenied

        with pytest.raises(NotionDenied):
            await client.workspace_name()
    finally:
        await client.close()


def test_property_values() -> None:
    assert property_value({"type": "number", "number": 3}) == 3
    assert property_value({"type": "select", "select": {"name": "A"}}) == "A"
    assert property_value(
        {"type": "date", "date": {"start": "2026-01-01", "end": "2026-01-03"}}
    ) == ("2026-01-01 → 2026-01-03")
    assert property_value({"type": "people", "people": [{"name": "Ada"}, {"id": "x"}]}) == ["Ada"]
    assert property_value({"type": "formula", "formula": {"type": "string", "string": "x"}}) == "x"
    assert (
        property_value({"type": "unique_id", "unique_id": {"prefix": "TCH", "number": 7}})
        == "TCH-7"
    )
    assert property_value(
        {"type": "rollup", "rollup": {"type": "array", "array": [{"type": "number", "number": 1}]}}
    ) == [1]


# --- End to end ---------------------------------------------------------------------------


@pytest.mark.db
async def test_notion_import_through_the_api(
    client: httpx.AsyncClient, alice: Account, make_account: Any
) -> None:
    app = client._transport.app  # type: ignore[attr-defined]
    services = app.state.services
    fake = FakeNotion()
    services.importer.notion_transport = httpx.MockTransport(fake.handler)
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports/notion"

    refused = await client.post(url, headers=alice.headers, json={"token": "mauvais"})
    assert refused.status_code == 400
    assert "token" in refused.json()["detail"]
    assert refused.json()["code"] == "notion_denied"

    response = await client.post(url, headers=alice.headers, json={"token": TOKEN})
    assert response.status_code == 202, response.text
    assert response.json()["source"] == "notion-api"
    assert response.json()["archive_name"] == "Mon Notion"
    job = await _wait(client, alice, response.json()["id"])
    assert job["status"] == "done", job
    assert job["report"]["pages"] == 6  # the template of the "Compte rendu" button too
    assert job["report"]["databases"] == 1
    assert job["report"]["files"] == 3  # image and two covers
    assert TOKEN not in json.dumps(job)

    root = (await services.store.load(alice.root_doc_id)).doc
    tree = {n.title: n for n in read_tree(root)}
    folder = next(n for t, n in tree.items() if t.startswith("Notion import — Mon Notion — "))
    assert tree["Accueil"].parent_id == folder.id
    assert tree["Écrire"].parent_id == tree["Tâches"].id
    assert {t.name for t in read_tags(root).tags} == {"projet", "urgent"}
    # The row values are in the database document, not in the root entries (#4).
    assert tree["Tâches"].kind == "database"
    assert root.get("pages", type=Map)[str(tree["Tâches"].id)]["description"] == "Suivi des tâches"
    db = (await services.store.load(str(tree["Tâches"].id))).doc
    columns = {p.name: p for p in read_properties(db)}
    assert list(columns) == ["Statut", "Note", "Échéance", "Fait", "Liée"]
    assert {p.display for p in columns.values()} == {"always"}
    note = db.get("properties", type=Map)[str(columns["Note"].id)]
    assert note["numberFormat"] == "EUR"
    assert [o.name for o in columns["Statut"].options] == ["À faire", "En cours", "Fini"]
    by_name = {p.name: v for p, v in page_values(db, tree["Écrire"].id)}
    assert by_name["Fait"] is False
    assert by_name["Échéance"] == {"start": "2026-12-15"}
    statut = columns["Statut"]
    assert by_name["Statut"] == next(o.id for o in statut.options if o.name == "En cours")
    assert page_values(root, tree["Écrire"].id) == []
    assert read_properties(root) == []
    page_doc = (await services.store.load(str(tree["Accueil"].id))).doc
    content = fragment_to_json(page_doc.get("content", type=XmlFragment))
    image = _find(content, "image")[0]
    served = await client.get(f"/api/v1/files/{image['attrs']['fileId']}", headers=alice.headers)
    assert served.content == PNG
    # The temporary folder of the files is gone.
    await asyncio.sleep(0.05)
    assert not (services.settings.imports_dir / job["id"]).exists()

    # A reader cannot start an import.
    shared = await client.post("/api/v1/workspaces", headers=alice.headers, json={"name": "Équipe"})
    reader = await make_account(shared.json()["id"], "viewer")
    denied = await client.post(
        f"/api/v1/workspaces/{shared.json()['id']}/imports/notion",
        headers=reader.headers,
        json={"token": TOKEN},
    )
    assert denied.status_code == 403


# --- Relations and rollups between imported databases (#418) ------------------------------


def _rollup(relation: tuple[str, str], read: tuple[str, str], function: str) -> dict[str, Any]:
    return {
        "type": "rollup",
        "rollup": {
            "relation_property_id": relation[0],
            "relation_property_name": relation[1],
            "rollup_property_id": read[0],
            "rollup_property_name": read[1],
            "function": function,
        },
    }


def _rolled(kind: str, value: Any) -> dict[str, Any]:
    return {"type": "rollup", "rollup": {"type": kind, kind: value, "function": "x"}}


class LinkedNotion:
    """Two databases linked by a two-way relation (Projets ↔ Tâches), rollups over it, and
    a relation to a database the connection cannot read."""

    def __init__(self) -> None:
        self.home = nid()
        self.projects, self.projects_source = nid(), nid()
        self.tasks, self.tasks_source = nid(), nid()
        self.elsewhere = nid()  # a database not imported
        self.ghost = nid()  # a page not imported
        self.p1, self.t1, self.t2 = nid(), nid(), nid()
        to_tasks = {"data_source_id": self.tasks_source, "database_id": self.tasks}
        to_projects = {"data_source_id": self.projects_source, "database_id": self.projects}
        self.schemas: dict[str, dict[str, Any]] = {
            self.projects_source: {
                "Nom": {"id": "title", "type": "title", "title": {}},
                "Tâches": {
                    "id": "tk",
                    "type": "relation",
                    "relation": {
                        **to_tasks,
                        "type": "dual_property",
                        "dual_property": {
                            "synced_property_id": "pj",
                            "synced_property_name": "Projet",
                        },
                    },
                },
                "Nombre": {"id": "nb", **_rollup(("tk", "Tâches"), ("du", "Durée"), "count")},
                "Total": {"id": "to", **_rollup(("tk", "Tâches"), ("du", "Durée"), "sum")},
                "Période": {
                    "id": "pe",
                    **_rollup(("tk", "Tâches"), ("ec", "Échéance"), "date_range"),
                },
                "Début": {
                    "id": "de",
                    **_rollup(("tk", "Tâches"), ("ec", "Échéance"), "earliest_date"),
                },
                # No Trameo equivalent: kept as values.
                "Médiane": {"id": "me", **_rollup(("tk", "Tâches"), ("du", "Durée"), "median")},
                # `list` does not apply to checkboxes: kept as values.
                "Faits": {
                    "id": "fa",
                    **_rollup(("tk", "Tâches"), ("ft", "Fait"), "show_original"),
                },
                "Docs": {
                    "id": "dc",
                    "type": "relation",
                    "relation": {
                        "database_id": self.elsewhere,
                        "data_source_id": nid(),
                        "type": "single_property",
                        "single_property": {},
                    },
                },
            },
            self.tasks_source: {
                "Nom": {"id": "title", "type": "title", "title": {}},
                "Projet": {
                    "id": "pj",
                    "type": "relation",
                    "relation": {
                        **to_projects,
                        "type": "dual_property",
                        "dual_property": {
                            "synced_property_id": "tk",
                            "synced_property_name": "Tâches",
                        },
                    },
                },
                "Durée": {"id": "du", "type": "number", "number": {"format": "number"}},
                "Échéance": {"id": "ec", "type": "date", "date": {}},
                "Fait": {"id": "ft", "type": "checkbox", "checkbox": {}},
            },
        }
        self.databases = {
            self.projects: ("Projets", self.projects_source),
            self.tasks: ("Tâches", self.tasks_source),
        }
        projects_row = {
            "type": "data_source_id",
            "data_source_id": self.projects_source,
            "database_id": self.projects,
        }
        tasks_row = {
            "type": "data_source_id",
            "data_source_id": self.tasks_source,
            "database_id": self.tasks,
        }
        relation = "relation"
        self.rows: dict[str, list[dict[str, Any]]] = {
            self.projects_source: [
                page(
                    self.p1,
                    "Site",
                    projects_row,
                    title_name="Nom",
                    properties={
                        "Tâches": {
                            "type": relation,
                            relation: [{"id": self.t1}, {"id": self.ghost}, {"id": self.t2}],
                            "has_more": False,
                        },
                        "Nombre": _rolled("number", 2),
                        "Total": _rolled("number", 8),
                        "Période": _rolled("date", {"start": "2026-01-05", "end": "2026-02-10"}),
                        "Début": _rolled("date", {"start": "2026-01-05", "end": None}),
                        "Médiane": _rolled("number", 4),
                        "Faits": {
                            "type": "rollup",
                            "rollup": {
                                "type": "array",
                                "array": [
                                    {"type": "checkbox", "checkbox": True},
                                    {"type": "checkbox", "checkbox": False},
                                ],
                                "function": "show_original",
                            },
                        },
                        "Docs": {"type": relation, relation: [{"id": self.home}]},
                    },
                )
            ],
            self.tasks_source: [
                page(
                    task_id,
                    title,
                    tasks_row,
                    title_name="Nom",
                    properties={
                        "Projet": {"type": relation, relation: [{"id": self.p1}]},
                        "Durée": {"type": "number", "number": duration},
                        "Échéance": {"type": "date", "date": due},
                        "Fait": {"type": "checkbox", "checkbox": done},
                    },
                )
                for task_id, title, duration, due, done in (
                    (self.t1, "Maquette", 3, {"start": "2026-01-05", "end": None}, True),
                    (self.t2, "Code", 5, {"start": "2026-02-01", "end": "2026-02-10"}, False),
                )
            ],
        }
        self.pages = [page(self.home, "Accueil", {"type": "workspace", "workspace": True})]

    def source(self, source_id: str) -> dict[str, Any]:
        database = next(d for d, (_, s) in self.databases.items() if s == source_id)
        return {
            "object": "data_source",
            "id": source_id,
            "title": [rt(self.databases[database][0])],
            "parent": {"type": "database_id", "database_id": database},
            "properties": self.schemas[source_id],
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1/")
        if path == "users/me":
            return httpx.Response(200, json={"bot": {"workspace_name": "Liens"}})
        if path == "search":
            sources = [self.source(s) for _, s in self.databases.values()]
            return _paged([*self.pages, *sources], None, 100)
        if path.startswith("databases/") and path.split("/")[1] in self.databases:
            database = path.split("/")[1]
            title, source = self.databases[database]
            return httpx.Response(
                200,
                json={
                    "object": "database",
                    "id": database,
                    "title": [rt(title)],
                    "parent": {"type": "page_id", "page_id": self.home},
                    "data_sources": [{"id": source, "name": title}],
                },
            )
        if path.startswith("data_sources/"):
            source = path.split("/")[1]
            if source in self.rows:
                if path.endswith("/query"):
                    return _paged(self.rows[source], None, 100)
                return httpx.Response(200, json=self.source(source))
        if path.startswith("blocks/") and path.endswith("/children"):
            return _paged([], None, 100)
        return httpx.Response(404, json={"code": "object_not_found"})


async def test_notion_relations_and_rollups_between_databases(tmp_path: Path) -> None:
    fake = LinkedNotion()
    plan, _ = await _read(tmp_path, fake)
    items = {i.title: i for i in plan.items}
    projects, tasks = items["Projets"], items["Tâches"]
    p_columns = {c.name: c for c in projects.columns}
    t_columns = {c.name: c for c in tasks.columns}

    # The relation between imported databases is kept, its first side as a relation...
    stored = p_columns["Tâches"]
    assert stored.type == "relation"
    assert stored.relation_to == tasks.id
    assert stored.property_id is not None
    # ... the other side of the two-way relation as a reverse relation column.
    reverse = t_columns["Projet"]
    assert reverse.type == "reverseRelation"
    assert (reverse.source, reverse.source_property) == (projects.id, stored.property_id)
    assert all(c.type != "relation" for c in tasks.columns)
    # A relation to a database not imported stays text.
    assert p_columns["Docs"].type == "text"

    # Supported rollups become rollup columns reading the columns of Tâches.
    duration, due = t_columns["Durée"].property_id, t_columns["Échéance"].property_id
    assert duration is not None
    assert due is not None
    rollups = {
        c.name: (c.rollup_relation, c.rollup_column, c.rollup_function)
        for c in projects.columns
        if c.type == "rollup"
    }
    assert rollups == {
        "Nombre": (stored.property_id, duration, "count"),
        "Total": (stored.property_id, duration, "sum"),
        "Période": (stored.property_id, due, "range"),
        "Début": (stored.property_id, due, "min"),
    }
    # An unknown function (median) or one that does not apply (list of checkboxes) keeps
    # today's behaviour: no column, values of the type of the result.
    assert "Médiane" not in p_columns
    assert "Faits" not in p_columns

    # Values: the imported rows only (the page not imported is dropped); no value for the
    # rollups or the reverse relation.
    site = {p.name: (p.type, p.value) for p in items["Site"].properties}
    assert site == {
        "Tâches": ("relation", [str(items["Maquette"].id), str(items["Code"].id)]),
        "Médiane": ("number", 4),
        "Faits": ("text", "True, False"),
        "Docs": ("text", "Accueil"),
    }
    assert {p.name for p in items["Maquette"].properties} == {"Durée", "Échéance", "Fait"}


class ManyLinks(LinkedNotion):
    """#447: the project links to 32 tasks; its page object gives the first 25 only, the
    page property endpoint all of them, 10 at a time."""

    def __init__(self, *, readable: bool = True, answer: str = "pages") -> None:
        super().__init__()
        self.readable = readable
        # How the property endpoint answers (#525): "pages", "denied" (401), or "loop"
        # (the same cursor again and again).
        self.answer = answer
        tasks_row = self.rows[self.tasks_source][0]["parent"]
        extra = [nid() for _ in range(30)]
        self.rows[self.tasks_source] += [
            page(task, f"Tâche {n}", tasks_row, title_name="Nom") for n, task in enumerate(extra)
        ]
        self.linked = [self.t1, self.t2, *extra]
        site = self.rows[self.projects_source][0]["properties"]["Tâches"]
        site.update(id="tk", relation=[{"id": t} for t in self.linked[:25]], has_more=True)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1/")
        if path == f"pages/{self.p1}/properties/tk":
            if not self.readable:
                return httpx.Response(404, json={"code": "object_not_found"})
            if self.answer == "denied":
                return httpx.Response(401, json={"code": "unauthorized"})
            if self.answer == "loop":
                item = {"object": "property_item", "type": "relation", "relation": {"id": self.t1}}
                return httpx.Response(
                    200, json={"results": [item], "has_more": True, "next_cursor": "same"}
                )
            items = [
                {"object": "property_item", "type": "relation", "relation": {"id": t}}
                for t in self.linked
            ]
            return _paged(items, request.url.params.get("start_cursor"), 10)
        return super().handler(request)


async def test_notion_property_values_are_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#525: past `MAX_PROPERTY_VALUES`, the first values are kept and the report says so;
    a cursor given again ends the reading; a refused token stops the import."""
    monkeypatch.setattr(notion_module, "MAX_PROPERTY_VALUES", 28)
    plan, _ = await _read(tmp_path, ManyLinks())
    items = {i.title: i for i in plan.items}
    values = {p.name: p.value for p in items["Site"].properties}
    assert len(values["Tâches"]) == 28
    assert any("“Tâches” of “Site” read in part" in w and "28" in w for w in plan.warnings)

    monkeypatch.setattr(notion_module, "MAX_PROPERTY_VALUES", 10_000)
    plan, _ = await _read(tmp_path, ManyLinks(answer="loop"))
    items = {i.title: i for i in plan.items}
    assert {p.name: p.value for p in items["Site"].properties}["Tâches"] == [
        str(items["Maquette"].id)
    ] * 2

    with pytest.raises(NotionDenied):
        await _read(tmp_path, ManyLinks(answer="denied"))


async def test_notion_relation_beyond_25_values(tmp_path: Path) -> None:
    """#447: a relation with more values than the page object gives is read whole."""
    fake = ManyLinks()
    plan, _ = await _read(tmp_path, fake)
    items = {i.title: i for i in plan.items}
    values = {p.name: p.value for p in items["Site"].properties}
    assert len(values["Tâches"]) == 32
    assert values["Tâches"][:2] == [str(items["Maquette"].id), str(items["Code"].id)]
    assert str(items["Tâche 29"].id) in values["Tâches"]
    assert not [w for w in plan.warnings if "read in part" in w]


async def test_notion_relation_not_read_whole_is_reported(tmp_path: Path) -> None:
    fake = ManyLinks(readable=False)
    plan, _ = await _read(tmp_path, fake)
    items = {i.title: i for i in plan.items}
    values = {p.name: p.value for p in items["Site"].properties}
    assert len(values["Tâches"]) == 25
    assert any("“Tâches” of “Site” read in part" in w and "25" in w for w in plan.warnings)


async def test_notion_relation_one_way_and_order(tmp_path: Path) -> None:
    """A one-way relation is kept without a reverse column; when the database holding the
    synced side comes first, that side is the stored relation."""
    fake = LinkedNotion()
    # Tâches first: its "Projet" is the stored relation, "Tâches" of Projets the reverse.
    fake.databases = dict(reversed(list(fake.databases.items())))
    plan, _ = await _read(tmp_path, fake)
    items = {i.title: i for i in plan.items}
    projects, tasks = items["Projets"], items["Tâches"]
    p_columns = {c.name: c for c in projects.columns}
    t_columns = {c.name: c for c in tasks.columns}
    assert t_columns["Projet"].type == "relation"
    assert t_columns["Projet"].relation_to == projects.id
    assert p_columns["Tâches"].type == "reverseRelation"
    assert p_columns["Tâches"].source_property == t_columns["Projet"].property_id
    # The rollups read the reverse relation.
    assert p_columns["Total"].rollup_relation == p_columns["Tâches"].property_id
    values = {p.name: p.value for p in items["Maquette"].properties}
    assert values["Projet"] == [str(items["Site"].id)]
    assert "Tâches" not in {p.name for p in items["Site"].properties}

    one_way = LinkedNotion()
    relation = one_way.schemas[one_way.projects_source]["Tâches"]["relation"]
    relation["type"] = "single_property"
    relation.pop("dual_property")
    plan, _ = await _read(tmp_path, one_way)
    items = {i.title: i for i in plan.items}
    t_columns = {c.name: c for c in items["Tâches"].columns}
    # Without a reverse column, "Projet" of Tâches (its own relation) is kept as well.
    assert t_columns["Projet"].type == "relation"
    assert {c.name: c.type for c in items["Projets"].columns}["Tâches"] == "relation"


@pytest.mark.db
async def test_notion_relations_and_rollups_through_the_api(
    client: httpx.AsyncClient, alice: Account
) -> None:
    app = client._transport.app  # type: ignore[attr-defined]
    services = app.state.services
    fake = LinkedNotion()
    services.importer.notion_transport = httpx.MockTransport(fake.handler)
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports/notion"
    response = await client.post(url, headers=alice.headers, json={"token": TOKEN})
    assert response.status_code == 202, response.text
    job = await _wait(client, alice, response.json()["id"])
    assert job["status"] == "done", job

    root = (await services.store.load(alice.root_doc_id)).doc
    tree = {n.title: n for n in read_tree(root)}
    projects_id, tasks_id = tree["Projets"].id, tree["Tâches"].id
    projects = (await services.store.load(str(projects_id))).doc
    tasks = (await services.store.load(str(tasks_id))).doc
    p_columns = {p.name: p for p in read_properties(projects)}
    t_columns = {p.name: p for p in read_properties(tasks)}
    assert p_columns["Tâches"].type == "relation"
    assert p_columns["Tâches"].relation_to == str(tasks_id)
    assert t_columns["Projet"].type == "reverseRelation"
    assert t_columns["Projet"].source == str(projects_id)
    assert t_columns["Projet"].source_property == p_columns["Tâches"].id
    assert p_columns["Total"].type == "rollup"
    assert p_columns["Total"].rollup_column == t_columns["Durée"].id
    assert {p.display for p in p_columns.values()} == {"always"}
    values = {p.name: v for p, v in page_values(projects, tree["Site"].id)}
    assert values["Tâches"] == [str(tree["Maquette"].id), str(tree["Code"].id)]

    async def load(doc_id: str) -> Any:
        return (await services.store.load(doc_id)).doc

    # The rollups and the reverse relation compute from the imported documents.
    linked = await load_linked(root, projects_id, projects, load)
    site = linked.values[str(tree["Site"].id)]
    assert site[p_columns["Nombre"].id] == 2
    assert site[p_columns["Total"].id] == 8
    assert site[p_columns["Période"].id] == {"start": "2026-01-05", "end": "2026-02-10"}
    assert site[p_columns["Début"].id] == {"start": "2026-01-05"}
    reverse = await load_linked(root, tasks_id, tasks, load)
    assert reverse.values[str(tree["Code"].id)][t_columns["Projet"].id] == [str(tree["Site"].id)]


@pytest.mark.db
async def test_notion_rollups_count_every_linked_row(
    client: httpx.AsyncClient, alice: Account
) -> None:
    """#447: rollups on a relation of more than 25 values read them all."""
    services = client._transport.app.state.services  # type: ignore[attr-defined]
    services.importer.notion_transport = httpx.MockTransport(ManyLinks().handler)
    url = f"/api/v1/workspaces/{alice.workspace_id}/imports/notion"
    response = await client.post(url, headers=alice.headers, json={"token": TOKEN})
    assert response.status_code == 202, response.text
    job = await _wait(client, alice, response.json()["id"])
    assert job["status"] == "done", job

    async def load(doc_id: str) -> Any:
        return (await services.store.load(doc_id)).doc

    root = await load(alice.root_doc_id)
    tree = {n.title: n for n in read_tree(root)}
    projects = await load(str(tree["Projets"].id))
    columns = {p.name: p for p in read_properties(projects)}
    values = {p.name: v for p, v in page_values(projects, tree["Site"].id)}
    assert len(values["Tâches"]) == 32
    linked = await load_linked(root, tree["Projets"].id, projects, load)
    assert linked.values[str(tree["Site"].id)][columns["Nombre"].id] == 32


async def test_notion_covers(tmp_path: Path) -> None:
    fake = FakeNotion()
    plan, _ = await _read(tmp_path, fake)
    items = {i.title: i for i in plan.items}
    files = {f.id: f for f in plan.files}
    home = items["Accueil"].cover
    assert home is not None
    assert home.file_id in files
    assert files[home.file_id].name == "couverture.png"
    gallery = items["Autre"].cover
    assert gallery is not None
    assert gallery.file_id in files
    assert files[gallery.file_id].name == "gradients_2.png"
    assert items["Sous-page"].cover == Cover(None, None, "https://images.example/montagne.jpg")
    assert items["Écrire"].cover is None


async def test_notion_files_whose_address_has_ended(tmp_path: Path) -> None:
    """#1238: past an hour, the page is read again for the new addresses of its files."""
    fake = FakeNotion()
    entry = fake.pages[2]

    def files(signature: str) -> dict[str, Any]:
        items = [
            {
                "type": "file",
                "name": name,
                "file": {"url": f"https://fichiers.example/{name}?sig={signature}"},
            }
            for name in ("contract.pdf", "gone.pdf", "plan.pdf")
        ]
        return {"id": "fl", "type": "files", "files": items}

    entry["properties"]["Documents"] = files("old")
    reads = 0
    answer = fake.handler

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal reads
        if request.url.host == "fichiers.example" and request.url.path.endswith(".pdf"):
            ended = "old" in str(request.url) or "gone" in request.url.path
            return httpx.Response(403) if ended else httpx.Response(200, content=b"%PDF")
        if request.url.path == f"/v1/pages/{entry['id']}":
            reads += 1
            fresh = {**entry, "properties": {**entry["properties"], "Documents": files("new")}}
            return httpx.Response(200, json=fresh)
        return answer(request)

    fake.handler = handler  # type: ignore[method-assign]
    plan, _ = await _read(tmp_path, fake)
    names = [f.name for f in plan.files]
    assert "contract.pdf" in names
    assert "plan.pdf" in names
    assert "gone.pdf" not in names
    assert reads == 1
    assert [w for w in plan.warnings if "not found" in w] == [
        "Notion file not found, ignored: gone.pdf"
    ]


async def test_notion_custom_icons(tmp_path: Path) -> None:
    """#22: an image uploaded as icon is downloaded; Notion's own icons are not."""
    fake = FakeNotion()
    fake.pages[2]["icon"] = {
        "type": "file",
        "file": {"url": "https://fichiers.example/logo.png?sig=2"},
    }
    fake.pages[1]["icon"] = {
        "type": "external",
        "external": {"url": "https://www.notion.so/icons/pizza_blue.svg"},
    }
    plan, _ = await _read(tmp_path, fake)
    items = {i.title: i for i in plan.items}
    files = {f.id: f for f in plan.files}
    icon = items["Autre"].icon
    assert icon is not None
    assert icon.startswith("file:")
    assert files[UUID(icon.removeprefix("file:"))].name == "logo.png"
    assert items["Sous-page"].icon == "icon:pizza:blue"
    assert not any("pizza" in str(r.url) for r in fake.file_requests)


def test_notion_native_icons() -> None:
    assert notion_icon({"type": "emoji", "emoji": "🚀"}) == "🚀"
    assert notion_icon(
        {"type": "icon", "icon": {"name": "currency-coin", "color": "lightgray"}}
    ) == ("icon:coins:lightgray")
    assert notion_icon({"type": "icon", "icon": {"name": "list", "color": "gray"}}) == "icon:list"
    assert notion_icon({"type": "icon", "icon": {"name": "user-circle"}}) == "icon:circle-user"
    assert notion_icon({"type": "icon", "icon": {"name": "circle-remove", "color": "red"}}) == (
        "icon:circle-minus:red"
    )
    assert notion_icon({"type": "icon", "icon": {"name": "add", "color": "green"}}) == (
        "icon:plus:green"
    )
    # Address of a native icon, and name derived from the words of the Notion name.
    url = "https://www.notion.so/icons/pizza_blue.svg"
    assert notion_icon({"type": "external", "external": {"url": url}}) == "icon:pizza:blue"
    assert trameo_icon_name("star_circle") == "star"
    assert trameo_icon_name("book-open") == "book-open"
    # Unknown icon: a circle of the same color, and its name for the report.
    unknown: list[str] = []
    icon = {"type": "icon", "icon": {"name": "zorglub", "color": "pink"}}
    assert notion_icon(icon, unknown.append) == "icon:circle:pink"
    assert unknown == ["zorglub"]
    assert notion_icon({"type": "custom_emoji", "custom_emoji": {"id": "x"}}) is None
    # Always within the `icon` column.
    for name in TRAMEO_ICONS:
        assert len(f"icon:{name}:lightgray") <= 32


def test_icon_set_same_as_the_client() -> None:
    source = (Path(__file__).parents[2] / "packages/editor/src/icons.tsx").read_text("utf-8")
    block = source[
        source.index("export const NATIVE_ICONS") : source.index("export const ICON_COLORS")
    ]
    names = set(re.findall(r'^\s+"?([a-z0-9-]+)"?: [A-Z]', block, re.M))
    assert names == TRAMEO_ICONS


def test_notion_dates() -> None:
    from trameo.transfer.notion import date_node, notion_date

    assert notion_date("2026-09-03") == "2026-09-03"
    assert notion_date("2026-09-03T14:00:00.000+02:00") == "2026-09-03T12:00Z"
    assert notion_date("2026-09-03T14:00:00.000", "Europe/Paris") == "2026-09-03T12:00Z"
    assert notion_date("2026-09-03T14:00:00.000", "Pas/Un_Fuseau") == "2026-09-03T14:00Z"
    assert notion_date("2026-02-30") is None
    assert notion_date(None) is None
    # End of another kind than the start: brought back to the same kind.
    mixed = date_node({"start": "2026-09-03", "end": "2026-09-05T10:00:00.000+00:00"})
    assert mixed == {"type": "date", "attrs": {"start": "2026-09-03", "end": "2026-09-05"}}
    assert date_node({"start": None}) is None


# --- File downloads: address guard and redirects (#147) ----------------------------------


async def test_file_download_follows_redirects_hop_by_hop(tmp_path: Path) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/next"})
        if request.url.path == "/next":
            return httpx.Response(307, headers={"location": "https://cdn.example/final.png"})
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})

    client = NotionClient(TOKEN, transport=httpx.MockTransport(handler))
    try:
        size, kind = await client.download(
            "https://files.example/start", tmp_path / "f", limit=None
        )
    finally:
        await client.close()
    assert (size, kind) == (len(PNG), "image/png")
    assert seen == [
        "https://files.example/start",
        "https://files.example/next",
        "https://cdn.example/final.png",
    ]


@pytest.mark.parametrize(
    "location",
    ["http://files.example/plain", "file:///etc/passwd", "https://[server]/share", None],
)
async def test_file_download_refuses_bad_redirects(tmp_path: Path, location: str | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {"location": location} if location else {}
        return httpx.Response(302, headers=headers)

    client = NotionClient(TOKEN, transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(_Missing):
            await client.download("https://files.example/a", tmp_path / "f", limit=None)
    finally:
        await client.close()
    assert not (tmp_path / "f").exists()


async def test_file_download_stops_after_too_many_redirects(tmp_path: Path) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(302, headers={"location": f"/hop{calls}"})

    client = NotionClient(TOKEN, transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(_Missing):
            await client.download("https://files.example/a", tmp_path / "f", limit=None)
    finally:
        await client.close()
    assert calls == MAX_FILE_REDIRECTS + 1


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/x",
        "https://[::1]/x",
        "https://169.254.169.254/latest",
        "https://localhost/x",
    ],
)
async def test_file_download_refuses_private_addresses(tmp_path: Path, url: str) -> None:
    # No test transport: the real guarded client, which refuses before connecting.
    client = NotionClient(TOKEN)
    try:
        with pytest.raises(_Missing) as caught:
            await client.download(url, tmp_path / "f", limit=None)
    finally:
        await client.close()
    assert isinstance(caught.value.__cause__, BlockedAddress)


def test_unique_id_planned_as_text() -> None:
    no_rel = lambda _id: None
    assert planned_property(
        "ID", {"type": "unique_id", "unique_id": {"prefix": None, "number": 7}}, no_rel
    ) == PlannedValue("ID", "text", "7")
    assert planned_property(
        "ID", {"type": "unique_id", "unique_id": {"prefix": "", "number": 0}}, no_rel
    ) == PlannedValue("ID", "text", "0")
    assert planned_property(
        "ID", {"type": "unique_id", "unique_id": {"prefix": "TCH", "number": 7}}, no_rel
    ) == PlannedValue("ID", "text", "TCH-7")
    assert (
        planned_property(
            "ID", {"type": "unique_id", "unique_id": {"prefix": None, "number": None}}, no_rel
        )
        is None
    )
