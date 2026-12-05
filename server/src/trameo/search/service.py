"""Search index of the pages (ADR 0021): writing `page_search`, and the search query.

A page is found by its title (full words, word starts, or approximately), its content, its
properties and tags, and its values when it is a database row. Results are ranked: title
first, then properties, then content.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine


class IndexedProps(Protocol):
    """Properties text of a page (`trameo.documents.search_text.PageProps`)."""

    @property
    def props(self) -> str: ...
    @property
    def template(self) -> bool: ...


# Markers around the matched words of a snippet; the client turns them into highlights.
MARK_START = "\u0002"
MARK_END = "\u0003"
MAX_QUERY_WORDS = 8
MAX_LIMIT = 50


@dataclass(frozen=True, slots=True)
class Unindexed:
    page_id: UUID
    workspace_id: UUID
    # The database holding the page when it is a row.
    database_id: UUID | None


@dataclass(frozen=True, slots=True)
class Showing:
    """A page (or a synced content) that shows a synced content (ADR 0028)."""

    page_id: UUID
    # The page is itself the content of a synced block.
    synced: bool
    trashed: bool


@dataclass(frozen=True, slots=True)
class SearchHit:
    id: UUID
    workspace_id: UUID
    title: str
    icon: str | None
    kind: str
    parent_id: UUID | None
    snippet: str
    score: float


def query_words(query: str) -> list[str]:
    """Words of a query: letters and digits only, so they cannot break a tsquery."""
    return re.findall(r"\w+", query.lower())[:MAX_QUERY_WORDS]


def prefix_tsquery(words: list[str]) -> str:
    """Every word must match, the last one as a word start (search as you type)."""
    if not words:
        return ""
    parts = [*words[:-1], f"{words[-1]}:*"]
    return " & ".join(parts)


_HEADLINE = (
    "MaxFragments=1, MaxWords=20, MinWords=8, ShortWord=2, "
    f'FragmentDelimiter=" … ", StartSel={MARK_START}, StopSel={MARK_END}'
)

_SEARCH = text(
    """
    WITH q AS (
      SELECT to_tsquery('trameo_fr', :tsquery) AS query, trameo_fold(:plain) AS plain
    ),
    found AS (
      SELECT p.id, p.workspace_id, p.title, p.icon, p.kind, p.parent_id, s.body, s.props,
             s.row_props,
             to_tsvector('trameo_fr', p.title) AS title_tsv,
             coalesce(s.tsv, ''::tsvector) AS tsv,
             trameo_fold(p.title) AS folded
      FROM pages p
      LEFT JOIN page_search s ON s.page_id = p.id, q
      WHERE p.workspace_id IN :workspaces
        AND p.trashed_at IS NULL
        AND p.kind <> 'synced'
        AND NOT coalesce(s.template, false)
        AND (
          s.tsv @@ q.query
          OR to_tsvector('trameo_fr', p.title) @@ q.query
          OR trameo_fold(p.title) LIKE '%' || q.plain || '%'
          OR (length(q.plain) >= 3 AND trameo_fold(p.title) % q.plain)
        )
    )
    SELECT f.id, f.workspace_id, f.title, f.icon, f.kind, f.parent_id,
           CASE WHEN f.tsv @@ q.query THEN
             ts_headline('trameo_fr',
               concat_ws(' · ', nullif(f.row_props, ''), nullif(f.props, ''), f.body),
               q.query, :headline)
           ELSE left(f.body, 160) END AS snippet,
           (CASE WHEN f.folded = q.plain THEN 4 ELSE 0 END)
           + (CASE WHEN f.folded LIKE q.plain || '%' THEN 2 ELSE 0 END)
           + (CASE WHEN f.title_tsv @@ q.query THEN 1.5 ELSE 0 END)
           + similarity(f.folded, q.plain)
           + ts_rank(f.tsv, q.query) AS score
    FROM found f, q
    ORDER BY score DESC, f.title
    LIMIT :limit
    """
).bindparams(bindparam("workspaces", expanding=True))

_UPSERT_BODY = text(
    """
    INSERT INTO page_search (page_id, body, synced_ids, body_indexed_at)
    SELECT p.id, :body, CAST(:synced_ids AS uuid[]), now() FROM pages p WHERE p.id = :page_id
    ON CONFLICT (page_id) DO UPDATE
      SET body = excluded.body, synced_ids = excluded.synced_ids,
          body_indexed_at = excluded.body_indexed_at
    """
)

_CURRENT_BODY = text("SELECT body, synced_ids FROM page_search WHERE page_id = :page_id FOR UPDATE")

# Pages that show a synced content (ADR 0028), directly or through other synced contents.
_SHOWING = text(
    """
    WITH RECURSIVE showing(page_id, depth) AS (
      SELECT s.page_id, 1 FROM page_search s WHERE CAST(:sync_id AS uuid) = ANY(s.synced_ids)
      UNION
      SELECT s.page_id, sh.depth + 1
      FROM showing sh
      JOIN pages p ON p.id = sh.page_id AND p.kind = 'synced'
      JOIN page_search s ON p.id = ANY(s.synced_ids)
      WHERE sh.depth < 8
    )
    SELECT DISTINCT p.id, p.kind = 'synced' AS synced, p.trashed_at IS NOT NULL AS trashed
    FROM showing sh JOIN pages p ON p.id = sh.page_id
    """
)

_UPSERT_PROPS = text(
    """
    INSERT INTO page_search (page_id, props, template)
    SELECT p.id, :props, :template FROM pages p WHERE p.id = :page_id
    ON CONFLICT (page_id) DO UPDATE
      SET props = excluded.props, template = excluded.template
      WHERE page_search.props IS DISTINCT FROM excluded.props
         OR page_search.template IS DISTINCT FROM excluded.template
    """
)

_UPSERT_ROW = text(
    """
    INSERT INTO page_search (page_id, row_props)
    SELECT p.id, :row_props FROM pages p WHERE p.id = :page_id
    ON CONFLICT (page_id) DO UPDATE
      SET row_props = excluded.row_props
      WHERE page_search.row_props IS DISTINCT FROM excluded.row_props
    """
)


class SearchService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def write_body(self, page_id: UUID, body: str, synced_ids: Sequence[UUID] = ()) -> bool:
        """Content of a page and the synced contents it shows (ADR 0028); ignored while the
        page is not in the tree projection yet. True if the indexed text changed."""
        ids = [str(i) for i in synced_ids]
        async with self._engine.begin() as conn:
            before = (await conn.execute(_CURRENT_BODY, {"page_id": page_id})).first()
            await conn.execute(_UPSERT_BODY, {"page_id": page_id, "body": body, "synced_ids": ids})
        return before is None or before.body != body

    async def showing(self, sync_id: UUID) -> list[Showing]:
        """Pages and synced contents that show a synced content, directly or not."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(_SHOWING, {"sync_id": str(sync_id)})
            return [Showing(row.id, row.synced, row.trashed) for row in rows]

    async def write_props(self, values: Mapping[UUID, IndexedProps]) -> None:
        rows = [
            {"page_id": page_id, "props": p.props, "template": p.template}
            for page_id, p in values.items()
        ]
        if rows:
            async with self._engine.begin() as conn:
                await conn.execute(_UPSERT_PROPS, rows)

    async def write_rows(self, values: Mapping[UUID, str]) -> None:
        rows = [{"page_id": page_id, "row_props": text} for page_id, text in values.items()]
        if rows:
            async with self._engine.begin() as conn:
                await conn.execute(_UPSERT_ROW, rows)

    async def unindexed(self, workspace_id: UUID | None = None) -> list[Unindexed]:
        """Pages of the tree whose content was never indexed (new, imported, restored)."""
        sql = """
            SELECT p.id, p.workspace_id, parent.kind = 'database' AS in_database, p.parent_id
            FROM pages p
            LEFT JOIN page_search s ON s.page_id = p.id
            LEFT JOIN pages parent ON parent.id = p.parent_id
            WHERE s.body_indexed_at IS NULL
        """
        params: dict[str, object] = {}
        if workspace_id is not None:
            sql += " AND p.workspace_id = :workspace_id"
            params["workspace_id"] = workspace_id
        async with self._engine.connect() as conn:
            rows = await conn.execute(text(sql), params)
            return [
                Unindexed(row.id, row.workspace_id, row.parent_id if row.in_database else None)
                for row in rows
            ]

    async def search(
        self, query: str, workspaces: Iterable[UUID], limit: int = 20
    ) -> list[SearchHit]:
        ids = list(workspaces)
        words = query_words(query)
        if not ids or not words:
            return []
        params = {
            "tsquery": prefix_tsquery(words),
            "plain": " ".join(words),
            "workspaces": ids,
            "limit": max(1, min(limit, MAX_LIMIT)),
            "headline": _HEADLINE,
        }
        async with self._engine.connect() as conn:
            rows = await conn.execute(_SEARCH, params)
            return [
                SearchHit(
                    id=row.id,
                    workspace_id=row.workspace_id,
                    title=row.title,
                    icon=row.icon,
                    kind=row.kind,
                    parent_id=row.parent_id,
                    snippet=(row.snippet or "").strip(),
                    score=float(row.score),
                )
                for row in rows
            ]
