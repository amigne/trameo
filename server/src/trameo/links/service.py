"""The `page_links` projection (#98, ADR 0056): writing it, and the linked pages of a page.

Each document the links are read from (a page's document, or a workspace's root document)
is an *origin*: its links are replaced in one go whenever it is read again, and
`page_link_origins` remembers it was read, so the catch-up only reads the others.

Reads join the `pages` projection: only pages of the page's workspace outside the trash are
given, whatever the stored links say (a page moved or deleted since).
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

LinkKind = Literal["content", "relation"]


class FoundLink(Protocol):
    """A link read from a document (`trameo.documents.page_links.PageLink`)."""

    @property
    def source_id(self) -> UUID: ...
    @property
    def target_id(self) -> UUID: ...
    @property
    def kind(self) -> str: ...
    @property
    def excerpt(self) -> str | None: ...


@dataclass(frozen=True, slots=True)
class LinkedPage:
    page_id: UUID
    title: str
    icon: str | None
    kind: LinkKind
    excerpt: str | None
    # Written in a synced block the page shows, not in the page itself (#446).
    synced: bool


@dataclass(frozen=True, slots=True)
class PageLinks:
    incoming: list[LinkedPage]
    outgoing: list[LinkedPage]


@dataclass(frozen=True, slots=True)
class GraphNode:
    page_id: UUID
    title: str
    icon: str | None
    kind: str
    parent_id: UUID | None
    tag_ids: list[UUID]


@dataclass(frozen=True, slots=True)
class GraphEdge:
    source_id: UUID
    target_id: UUID
    kind: LinkKind


@dataclass(frozen=True, slots=True)
class WorkspaceGraph:
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    # More items than `MAX_GRAPH_NODES`: only the most linked ones are given.
    truncated: bool = False


# Items of a graph at most (#459); same bound in the web client (`graph-model.ts`).
MAX_GRAPH_NODES = 2000


@dataclass(frozen=True, slots=True)
class Unprojected:
    """A document whose links were never read: a page, or a workspace's root document
    (`page_id` None)."""

    workspace_id: UUID
    page_id: UUID | None


MAX_EXCERPT = 400

_DELETE = text("DELETE FROM page_links WHERE origin_id = :origin")
_INSERT = text(
    """
    INSERT INTO page_links
      (origin_id, workspace_id, source_page_id, target_page_id, kind, excerpt, position)
    VALUES (:origin, :workspace, :source, :target, :kind, :excerpt, :position)
    """
)
_MARK = text(
    """
    INSERT INTO page_link_origins (origin_id, workspace_id, projected_at)
    VALUES (:origin, :workspace, now())
    ON CONFLICT (origin_id) DO UPDATE
      SET workspace_id = excluded.workspace_id, projected_at = excluded.projected_at
    """
)
_LOCK = text("SELECT pg_advisory_xact_lock(hashtextextended(CAST(:origin AS text), 98))")

# The links of the pages of a workspace, as `links`: those written in each page, then those
# written in the synced blocks it shows, directly or inside one another (#446). What each
# page shows is known from the search index (ADR 0028).
_LINKS = """
    WITH RECURSIVE shown (page_id, content_id) AS (
      SELECT p.id, unnest(s.synced_ids)
      FROM pages p JOIN page_search s ON s.page_id = p.id
      WHERE p.workspace_id = :workspace_id AND p.kind <> 'synced' AND s.synced_ids <> '{}'
      UNION
      SELECT shown.page_id, unnest(s.synced_ids)
      FROM shown
      JOIN pages c ON c.id = shown.content_id
      JOIN page_search s ON s.page_id = c.id
      WHERE c.workspace_id = :workspace_id AND c.kind = 'synced'
    ),
    links AS (
      SELECT l.source_page_id, l.target_page_id, l.kind, l.excerpt, l.position,
             false AS synced
      FROM page_links l
      JOIN pages p ON p.id = l.source_page_id
      WHERE l.workspace_id = :workspace_id
        AND p.workspace_id = :workspace_id
        AND p.kind <> 'synced'
      UNION ALL
      SELECT shown.page_id, l.target_page_id, l.kind, l.excerpt, l.position, true
      FROM shown
      JOIN pages c ON c.id = shown.content_id
      JOIN page_links l ON l.source_page_id = c.id
      WHERE c.workspace_id = :workspace_id
        AND c.kind = 'synced'
        AND l.workspace_id = :workspace_id
        AND l.kind = 'content'
        AND l.target_page_id <> shown.page_id
    )
"""

# One row per linked page and kind (several relation properties, a row's values in its
# database and in the root document); the content link keeps its first excerpt.
_LINKED = """
    SELECT page_id, title, icon, kind, excerpt, synced FROM (
      SELECT DISTINCT ON (p.id, l.kind)
             p.id AS page_id, p.title, p.icon, l.kind, l.excerpt, l.synced
      FROM links l
      JOIN pages p ON p.id = l.{other}
      JOIN pages self ON self.id = l.{own}
      WHERE l.{own} = :page_id
        AND p.id <> :page_id
        AND p.workspace_id = :workspace_id
        AND self.workspace_id = :workspace_id
        -- Under a trashed page, a page is in the trash too (#458, #549).
        AND NOT p.in_trash
        AND p.kind <> 'synced'
      ORDER BY p.id, l.kind, l.synced, l.position
    ) linked
    ORDER BY lower(title), page_id, kind
"""
_INCOMING = text(_LINKS + _LINKED.format(own="target_page_id", other="source_page_id"))
_OUTGOING = text(_LINKS + _LINKED.format(own="source_page_id", other="target_page_id"))

# The items of a workspace's tree for its graph (#105): pages and folders outside the trash
# (a page under a trashed one is in the trash too, #549), without the contents of synced
# blocks nor templates and what they hold (known from the search index: a template made
# in the last seconds may show for a moment), with their tags.
_GRAPH_NODES = text(
    """
    WITH RECURSIVE hidden AS (
      SELECT p.id FROM pages p
      LEFT JOIN page_search s ON s.page_id = p.id
      WHERE p.workspace_id = :workspace_id
        AND (p.in_trash OR coalesce(s.template, false))
      UNION
      SELECT c.id FROM pages c
      JOIN hidden h ON c.parent_id = h.id
      WHERE c.workspace_id = :workspace_id
    )
    SELECT p.id, p.title, p.icon, p.kind, p.parent_id,
           coalesce(array_agg(t.id ORDER BY t.id) FILTER (WHERE t.id IS NOT NULL), '{}')
    FROM pages p
    LEFT JOIN page_tags pt ON pt.page_id = p.id
    LEFT JOIN tags t ON t.id = pt.tag_id AND t.workspace_id = :workspace_id
    WHERE p.workspace_id = :workspace_id
      AND p.kind <> 'synced'
      AND p.id NOT IN (SELECT id FROM hidden)
    GROUP BY p.id
    ORDER BY lower(p.title), p.id
    """
)
# The links between two items of the workspace, once per kind; the ends are checked
# against the nodes afterwards (trash, templates).
_GRAPH_EDGES = text(
    f"""
    {_LINKS}
    SELECT DISTINCT l.source_page_id, l.target_page_id, l.kind
    FROM links l
    JOIN pages t ON t.id = l.target_page_id
    WHERE t.workspace_id = :workspace_id
      AND l.source_page_id <> l.target_page_id
      AND l.kind IN ('content', 'relation')
    ORDER BY l.source_page_id, l.target_page_id, l.kind
    """  # noqa: S608 - only the constant _LINKS goes in
)

_UNPROJECTED_PAGES = """
    SELECT p.workspace_id, p.id FROM pages p
    WHERE NOT EXISTS (SELECT 1 FROM page_link_origins o WHERE o.origin_id = p.id)
      {where}
"""
_UNPROJECTED_ROOTS = """
    SELECT DISTINCT p.workspace_id FROM pages p
    WHERE NOT EXISTS (SELECT 1 FROM page_link_origins o WHERE o.origin_id = p.workspace_id)
      {where}
"""


class LinkService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def replace(
        self, origin_id: UUID, workspace_id: UUID, links: Sequence[FoundLink]
    ) -> None:
        """The links read from a document (a page id, or a workspace id for its root
        document) replace the ones it gave before."""
        rows = [
            {
                "origin": origin_id,
                "workspace": workspace_id,
                "source": link.source_id,
                "target": link.target_id,
                "kind": link.kind,
                "excerpt": link.excerpt[:MAX_EXCERPT] if link.excerpt else None,
                "position": position,
            }
            for position, link in enumerate(links)
            if link.source_id != link.target_id and link.kind in ("content", "relation")
        ]
        async with self._engine.begin() as conn:
            # Two writers of one origin (a catch-up and a change) must not interleave.
            await conn.execute(_LOCK, {"origin": str(origin_id)})
            await conn.execute(_DELETE, {"origin": origin_id})
            if rows:
                await conn.execute(_INSERT, rows)
            await conn.execute(_MARK, {"origin": origin_id, "workspace": workspace_id})

    async def linked(self, page_id: UUID, workspace_id: UUID) -> PageLinks:
        """Pages of the workspace outside the trash linking to `page_id`, and pages it links
        to, by title (case ignored) then id: once per kind of link."""
        params = {"page_id": page_id, "workspace_id": workspace_id}
        async with self._engine.connect() as conn:
            incoming = (await conn.execute(_INCOMING, params)).all()
            outgoing = (await conn.execute(_OUTGOING, params)).all()
        return PageLinks(
            [LinkedPage(*row) for row in incoming], [LinkedPage(*row) for row in outgoing]
        )

    async def graph(self, workspace_id: UUID) -> WorkspaceGraph:
        """The items of a workspace outside the trash (templates and synced contents left
        out), linked or not, and the links between them: once per pair and kind."""
        params = {"workspace_id": workspace_id}
        async with self._engine.connect() as conn:
            nodes = [GraphNode(*row) for row in await conn.execute(_GRAPH_NODES, params)]
            rows = (await conn.execute(_GRAPH_EDGES, params)).all()
        ids = {node.page_id for node in nodes}
        edges = [
            GraphEdge(source, target, kind)
            for source, target, kind in rows
            if source in ids and target in ids
        ]
        if len(nodes) <= MAX_GRAPH_NODES:
            return WorkspaceGraph(nodes, edges)
        # The most linked items, in their order otherwise; links between them only.
        degree: Counter[UUID] = Counter()
        for edge in edges:
            degree[edge.source_id] += 1
            degree[edge.target_id] += 1
        ranked = sorted(range(len(nodes)), key=lambda i: -degree[nodes[i].page_id])
        kept = sorted(ranked[:MAX_GRAPH_NODES])
        nodes = [nodes[i] for i in kept]
        ids = {node.page_id for node in nodes}
        edges = [e for e in edges if e.source_id in ids and e.target_id in ids]
        return WorkspaceGraph(nodes, edges, truncated=True)

    async def unprojected(self, workspace_id: UUID | None = None) -> list[Unprojected]:
        """Pages, synced contents and root documents whose links were never read (of one
        workspace, or all): new pages, existing ones when the projection was added, a
        restored backup."""
        where = "AND p.workspace_id = :workspace_id" if workspace_id is not None else ""
        params = {"workspace_id": workspace_id} if workspace_id is not None else {}
        async with self._engine.connect() as conn:
            roots = (await conn.execute(text(_UNPROJECTED_ROOTS.format(where=where)), params)).all()
            pages = (await conn.execute(text(_UNPROJECTED_PAGES.format(where=where)), params)).all()
        return [Unprojected(row[0], None) for row in roots] + [
            Unprojected(row[0], row[1]) for row in pages
        ]

    # Cleanup (#114) ------------------------------------------------------------------

    async def cleanup(self, workspace_id: UUID) -> Cleanup:
        """What may clutter a workspace: pages that look like duplicates (same title),
        links to pages that are gone or in the trash, and pages at the root nothing links
        to. Items dismissed by a member are left out."""
        params = {"workspace_id": workspace_id}
        async with self._engine.connect() as conn:
            dismissed = {row[0] for row in await conn.execute(_DISMISSED, params)}
            duplicates: dict[str, list[CleanupPage]] = {}
            for key, *page in await conn.execute(_DUPLICATES, params):
                duplicates.setdefault(key, []).append(CleanupPage(*page))
            dead = [DeadLink(*row) for row in await conn.execute(_DEAD_LINKS, params)]
            orphans = [CleanupPage(*row) for row in await conn.execute(_ORPHANS, params)]
        groups = [
            pages
            for pages in duplicates.values()
            if duplicate_key([p.page_id for p in pages]) not in dismissed
        ]
        dead_kept = [d for d in dead if dead_link_key(d.source_id, d.target_id) not in dismissed]
        orphan_kept = [p for p in orphans if orphan_key(p.page_id) not in dismissed]
        # A large workspace could otherwise return an unbounded answer (#688).
        return Cleanup(
            duplicates=groups[:MAX_CLEANUP_ITEMS],
            dead_links=dead_kept[:MAX_CLEANUP_ITEMS],
            orphans=orphan_kept[:MAX_CLEANUP_ITEMS],
        )

    async def dismiss(self, workspace_id: UUID, key: str, user_id: UUID) -> None:
        """A member says an item is not clutter: it is no longer listed. A workspace keeps
        at most `MAX_DISMISSALS` of them (#688)."""
        async with self._engine.begin() as conn:
            await conn.execute(
                _DISMISS,
                {
                    "workspace_id": workspace_id,
                    "key": key[:MAX_KEY],
                    "user_id": user_id,
                    "max": MAX_DISMISSALS,
                },
            )

    async def restore_dismissed(self, workspace_id: UUID) -> int:
        """Lists again every item dismissed in the workspace."""
        async with self._engine.begin() as conn:
            result = await conn.execute(_UNDISMISS, {"workspace_id": workspace_id})
            return int(getattr(result, "rowcount", 0) or 0)


MAX_KEY = 2000
# A workspace's clean-up answer is cut to this many items per kind, and keeps at most this
# many dismissals, so neither grows without bound (#688).
MAX_CLEANUP_ITEMS = 200
MAX_DISMISSALS = 1000


@dataclass(frozen=True, slots=True)
class CleanupPage:
    page_id: UUID
    title: str
    icon: str | None
    parent_id: UUID | None


@dataclass(frozen=True, slots=True)
class DeadLink:
    source_id: UUID
    source_title: str
    source_icon: str | None
    target_id: UUID
    # The page in the trash, or None for a page that no longer exists.
    target_title: str | None
    excerpt: str | None


@dataclass(frozen=True, slots=True)
class Cleanup:
    duplicates: list[list[CleanupPage]]
    dead_links: list[DeadLink]
    orphans: list[CleanupPage]


def duplicate_key(page_ids: Sequence[UUID]) -> str:
    """A group of duplicates, by its pages: a new page with the same title lists it again."""
    return "duplicate:" + ",".join(sorted(str(p) for p in page_ids))


def dead_link_key(source_id: UUID, target_id: UUID) -> str:
    return f"dead:{source_id}:{target_id}"


def orphan_key(page_id: UUID) -> str:
    return f"orphan:{page_id}"


# Pages a person writes, as opposed to templates, rows of a database, scratchpad notes, items
# of the reading list and synced contents; outside the trash (a page under a trashed one is
# in the trash, #549).
_WRITTEN = """
    p.workspace_id = :workspace_id
    AND p.kind = 'page'
    AND NOT p.in_trash
    AND p.scratchpad_at IS NULL
    AND p.saved_at IS NULL
    AND NOT EXISTS (
      SELECT 1 FROM page_search s WHERE s.page_id = p.id AND s.template
    )
    AND NOT EXISTS (
      SELECT 1 FROM pages d WHERE d.id = p.parent_id AND d.kind = 'database'
    )
"""
_DUPLICATES = text(
    f"""
    WITH written AS (
      SELECT p.id, p.title, p.icon, p.parent_id,
             lower(regexp_replace(btrim(p.title), '\\s+', ' ', 'g')) AS norm
      FROM pages p
      WHERE {_WRITTEN} AND btrim(p.title) <> ''
    ),
    doubled AS (
      SELECT norm FROM written GROUP BY norm HAVING count(*) > 1
    )
    SELECT w.norm, w.id, w.title, w.icon, w.parent_id
    FROM written w JOIN doubled d ON d.norm = w.norm
    ORDER BY w.norm, w.id
    """  # noqa: S608 - only the constant _WRITTEN goes in
)
# Links of a page's content to a page that no longer exists or is in the trash, once per
# pair; the linking page outside the trash.
_DEAD_LINKS = text(
    f"""
    {_LINKS}
    SELECT DISTINCT ON (s.id, l.target_page_id)
           s.id, s.title, s.icon, l.target_page_id,
           CASE WHEN t.id IS NULL THEN NULL ELSE t.title END,
           l.excerpt
    FROM links l
    JOIN pages s ON s.id = l.source_page_id
    LEFT JOIN pages t ON t.id = l.target_page_id
    WHERE l.kind = 'content'
      AND NOT s.in_trash
      AND (t.id IS NULL OR (t.workspace_id = :workspace_id AND t.in_trash))
    ORDER BY s.id, l.target_page_id, l.synced, l.position
    """  # noqa: S608 - only the constant _LINKS goes in
)
# Pages at the root, without subpages, that no page outside the trash links to.
_ORPHANS = text(
    f"""
    {_LINKS}
    SELECT p.id, p.title, p.icon, p.parent_id
    FROM pages p
    WHERE {_WRITTEN}
      AND p.parent_id IS NULL
      AND NOT EXISTS (SELECT 1 FROM pages c WHERE c.parent_id = p.id AND NOT c.in_trash)
      AND NOT EXISTS (
        SELECT 1 FROM links l
        JOIN pages s ON s.id = l.source_page_id
        WHERE l.target_page_id = p.id
          AND l.source_page_id <> p.id
          AND NOT s.in_trash
      )
    ORDER BY lower(p.title), p.id
    """  # noqa: S608 - only the constants _LINKS and _WRITTEN go in
)
_DISMISSED = text("SELECT key FROM cleanup_dismissals WHERE workspace_id = :workspace_id")
_DISMISS = text(
    """
    INSERT INTO cleanup_dismissals (workspace_id, key, dismissed_by)
    SELECT :workspace_id, :key, :user_id
    WHERE (
        SELECT count(*) FROM cleanup_dismissals WHERE workspace_id = :workspace_id
    ) < :max
    ON CONFLICT (workspace_id, key) DO NOTHING
    """
)
_UNDISMISS = text("DELETE FROM cleanup_dismissals WHERE workspace_id = :workspace_id")
