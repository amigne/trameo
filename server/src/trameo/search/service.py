"""Search index of the pages (ADR 0021): writing `page_search`, and the search query.

A page is found by its title (full words, word starts, or approximately), its content, its
properties and tags, and its values when it is a database row. Results are ranked: title
first, then properties, then content.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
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
      SELECT to_tsquery('trameo_fr', :tsquery) AS query, trameo_fold(:plain) AS plain,
             -- `_` is a word character but a LIKE wildcard: escaped (#578).
             replace(trameo_fold(:plain), '_', '\\_') AS pattern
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
        AND NOT p.in_trash
        AND p.kind <> 'synced'
        AND NOT coalesce(s.template, false)
        AND (
          s.tsv @@ q.query
          OR to_tsvector('trameo_fr', p.title) @@ q.query
          OR trameo_fold(p.title) LIKE '%' || q.pattern || '%'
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
           + (CASE WHEN f.folded LIKE q.pattern || '%' THEN 2 ELSE 0 END)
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

# Bodies of a workspace to read again (#699): an AI access change may change what they show.
_STALE_WORKSPACE = text(
    """
    UPDATE page_search SET body_indexed_at = NULL
    WHERE body_indexed_at IS NOT NULL
      AND page_id IN (SELECT id FROM pages WHERE workspace_id = :workspace_id)
    """
)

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

# Synced contents of a workspace no page shows any more (#35): not reached from a page of
# the workspace (trash included), directly or through other synced contents of the same
# workspace. A synced id pasted into another workspace does not keep a content alive.
_ORPHANS = text(
    """
    WITH RECURSIVE shown(id) AS (
      SELECT unnest(s.synced_ids)
      FROM page_search s JOIN pages p ON p.id = s.page_id
      WHERE p.workspace_id = :workspace_id AND p.kind <> 'synced'
      UNION
      SELECT unnest(s.synced_ids)
      FROM shown
      JOIN pages p ON p.id = shown.id AND p.workspace_id = :workspace_id AND p.kind = 'synced'
      JOIN page_search s ON s.page_id = p.id
    )
    SELECT p.id FROM pages p
    WHERE p.workspace_id = :workspace_id AND p.kind = 'synced'
      AND NOT EXISTS (SELECT 1 FROM shown WHERE shown.id = p.id)
    """
)

# A page of the workspace whose content was never read: the orphans cannot be told yet.
_UNREAD = text(
    """
    SELECT 1 FROM pages p LEFT JOIN page_search s ON s.page_id = p.id
    WHERE p.workspace_id = :workspace_id AND s.body_indexed_at IS NULL
    LIMIT 1
    """
)

_UPSERT_PROPS = text(
    """
    INSERT INTO page_search (page_id, props, template)
    SELECT p.id, :props, :template FROM pages p
    WHERE p.id = :page_id AND p.workspace_id = :workspace_id
    ON CONFLICT (page_id) DO UPDATE
      SET props = excluded.props, template = excluded.template
      WHERE page_search.props IS DISTINCT FROM excluded.props
         OR page_search.template IS DISTINCT FROM excluded.template
    """
)

_UPSERT_ROW = text(
    """
    INSERT INTO page_search (page_id, row_props)
    SELECT p.id, :row_props FROM pages p
    WHERE p.id = :page_id AND p.workspace_id = :workspace_id
    ON CONFLICT (page_id) DO UPDATE
      SET row_props = excluded.row_props
      WHERE page_search.row_props IS DISTINCT FROM excluded.row_props
    """
)


@dataclass(frozen=True, slots=True)
class BodyWritten:
    """What a new reading of a page's content changed."""

    # The indexed text.
    text: bool
    # The synced contents it shows (ADR 0028).
    synced: bool


class SearchService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def write_body(
        self, page_id: UUID, body: str, synced_ids: Sequence[UUID] = ()
    ) -> BodyWritten:
        """Content of a page and the synced contents it shows (ADR 0028); ignored while the
        page is not in the tree projection yet."""
        ids = [str(i) for i in synced_ids]
        async with self._engine.begin() as conn:
            before = (await conn.execute(_CURRENT_BODY, {"page_id": page_id})).first()
            await conn.execute(_UPSERT_BODY, {"page_id": page_id, "body": body, "synced_ids": ids})
        if before is None:
            return BodyWritten(text=True, synced=bool(ids))
        return BodyWritten(
            text=before.body != body,
            synced=sorted(str(i) for i in before.synced_ids or ()) != sorted(ids),
        )

    async def stale_bodies(self, workspace_id: UUID) -> None:
        """Marks every indexed body of a workspace to be read again (#699). A body leaves out
        what the page shows from pages more restricted than itself (#670), so when a page's AI
        access changes the pages that show it (synced blocks, lists of pages, row templates,
        links) must be read again; which pages show which is not tracked, so the workspace is
        read again as a whole. Access changes are rare and this runs in the background."""
        async with self._engine.begin() as conn:
            await conn.execute(_STALE_WORKSPACE, {"workspace_id": workspace_id})

    async def refresh_orphans(self, workspace_id: UUID) -> list[UUID] | None:
        """Updates the synced contents of a workspace no page shows any more (#35): a content
        enters `synced_orphans` when it becomes one, and leaves it once a page shows it
        again. None (nothing changed) while a page of the workspace was never read."""
        async with self._engine.begin() as conn:
            await conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
                {"key": f"synced_orphans:{workspace_id}"},
            )
            if (await conn.execute(_UNREAD, {"workspace_id": workspace_id})).first():
                return None
            orphans = [
                row[0] for row in await conn.execute(_ORPHANS, {"workspace_id": workspace_id})
            ]
            await conn.execute(
                text(
                    "DELETE FROM synced_orphans WHERE workspace_id = :workspace_id"
                    " AND NOT (content_id = ANY(CAST(:ids AS uuid[])))"
                ),
                {"workspace_id": workspace_id, "ids": [str(i) for i in orphans]},
            )
            if orphans:
                await conn.execute(
                    text(
                        "INSERT INTO synced_orphans (content_id, workspace_id)"
                        " SELECT unnest(CAST(:ids AS uuid[])), :workspace_id"
                        " ON CONFLICT (content_id) DO NOTHING"
                    ),
                    {"workspace_id": workspace_id, "ids": [str(i) for i in orphans]},
                )
        return orphans

    async def expired_orphans(self, grace: timedelta) -> dict[UUID, list[UUID]]:
        """Synced contents orphaned for longer than `grace`, by workspace."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT content_id, workspace_id FROM synced_orphans"
                    " WHERE orphaned_at <= now() - CAST(:grace AS interval)"
                    " ORDER BY workspace_id, content_id"
                ),
                {"grace": grace},
            )
            found: dict[UUID, list[UUID]] = {}
            for content_id, workspace_id in rows:
                found.setdefault(workspace_id, []).append(content_id)
            return found

    async def synced_workspaces(self) -> list[UUID]:
        """Workspaces that have synced contents."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT DISTINCT workspace_id FROM pages WHERE kind = 'synced'")
            )
            return [row[0] for row in rows]

    async def forget_orphans(self, content_ids: Sequence[UUID]) -> None:
        """The contents were removed: they leave the table."""
        async with self._engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM synced_orphans WHERE content_id = ANY(CAST(:ids AS uuid[]))"),
                {"ids": [str(i) for i in content_ids]},
            )

    async def showing(self, sync_id: UUID) -> list[Showing]:
        """Pages and synced contents that show a synced content, directly or not."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(_SHOWING, {"sync_id": str(sync_id)})
            return [Showing(row.id, row.synced, row.trashed) for row in rows]

    async def write_props(self, workspace_id: UUID, values: Mapping[UUID, IndexedProps]) -> None:
        """Properties read from the root document of `workspace_id`: only its own pages are
        written, whatever ids that document names (#480)."""
        rows = [
            {
                "page_id": page_id,
                "props": p.props,
                "template": p.template,
                "workspace_id": workspace_id,
            }
            for page_id, p in values.items()
        ]
        if rows:
            async with self._engine.begin() as conn:
                await conn.execute(_UPSERT_PROPS, rows)

    async def write_rows(self, workspace_id: UUID, values: Mapping[UUID, str]) -> None:
        """Values of rows read from a database of `workspace_id`: only its own pages."""
        rows = [
            {"page_id": page_id, "row_props": text, "workspace_id": workspace_id}
            for page_id, text in values.items()
        ]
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
