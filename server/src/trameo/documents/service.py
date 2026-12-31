"""Public service of the documents module: projection of the tree and the tags into tables."""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from pycrdt import Doc
from sqlalchemy import (
    ARRAY,
    ColumnElement,
    Uuid,
    all_,
    bindparam,
    delete,
    func,
    literal,
    select,
    text,
    true,
    union_all,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.orm import InstrumentedAttribute

from trameo.core.debounce import Debouncer
from trameo.documents.models import Page, PageOwner, PageTag, Tag
from trameo.documents.tree import (
    SYNCED_KIND,
    PageNode,
    TagIndex,
    ai_levels,
    effective_parents,
    in_trash,
    projected_nodes,
    read_tags,
)

logger = logging.getLogger(__name__)

# Ids per statement when claiming page ids (PostgreSQL limits bound parameters).
_PROJECT_BATCH = 2000
_CLAIM_BATCH = 5000


def _not_among(column: InstrumentedAttribute[UUID], ids: list[UUID]) -> ColumnElement[bool]:
    """`column` is none of `ids`, given as one parameter however many they are."""
    return column != all_(bindparam(None, ids, ARRAY(Uuid)))


@dataclass(frozen=True, slots=True)
class TagInfo:
    id: UUID
    name: str
    color: str
    pages: int


@dataclass(frozen=True, slots=True)
class PageClaim:
    """The owner of a page id: a workspace, or None when nobody may use the id."""

    workspace_id: UUID | None


_FORGET_LINKS = text(
    "DELETE FROM page_links WHERE origin_id = ANY(:ids) OR source_page_id = ANY(:ids)"
)
_FORGET_LINK_ORIGINS = text("DELETE FROM page_link_origins WHERE origin_id = ANY(:ids)")


class DocumentService:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def replace_tree(
        self, workspace_id: UUID, nodes: list[PageNode], tags: TagIndex | None = None
    ) -> None:
        """Replaces the projection of a workspace's tree (and tags, if given).

        Items whose id belongs to another workspace (`PageOwner`) are left out.
        """
        async with self._engine.begin() as conn:
            nodes = await self._own_nodes(conn, workspace_id, nodes)
            await self._replace_tree(conn, workspace_id, nodes, tags)

    @staticmethod
    async def _own_nodes(
        conn: AsyncConnection, workspace_id: UUID, nodes: list[PageNode]
    ) -> list[PageNode]:
        """Claims the ids of the tree for this workspace; returns the nodes it owns."""
        if not nodes:
            return nodes
        ids = [node.id for node in nodes]
        for start in range(0, len(ids), _CLAIM_BATCH):
            batch = ids[start : start + _CLAIM_BATCH]
            await conn.execute(
                insert(PageOwner)
                .values([{"page_id": i, "workspace_id": workspace_id} for i in batch])
                .on_conflict_do_nothing()
            )
        foreign: set[UUID] = set()
        for start in range(0, len(ids), _CLAIM_BATCH):
            batch = ids[start : start + _CLAIM_BATCH]
            foreign.update(
                (
                    await conn.execute(
                        select(PageOwner.page_id).where(
                            PageOwner.page_id.in_(batch),
                            PageOwner.workspace_id.is_distinct_from(workspace_id),
                        )
                    )
                ).scalars()
            )
        if foreign:
            logger.warning(
                "workspace %s: %d page id(s) owned by another workspace left out",
                workspace_id,
                len(foreign),
            )
        return [node for node in nodes if node.id not in foreign]

    async def _replace_tree(
        self,
        conn: AsyncConnection,
        workspace_id: UUID,
        nodes: list[PageNode],
        tags: TagIndex | None,
    ) -> None:
        parents = effective_parents(nodes)
        trash = in_trash(nodes, parents)
        levels = ai_levels(nodes, parents)
        rows = [
            {
                "id": node.id,
                "workspace_id": workspace_id,
                "kind": node.kind,
                "parent_id": parents[node.id],
                "position": node.order,
                "title": node.title,
                "icon": node.icon,
                "trashed_at": (
                    datetime.fromtimestamp(node.trashed_at_ms / 1000, UTC)
                    if node.trashed_at_ms is not None
                    else None
                ),
                "in_trash": node.id in trash,
                "ai_access": levels.get(node.id, "all"),
                "review_at": node.review_at,
                "review_owner": node.review_owner,
                # Only a note at the root (of a personal workspace) is a scratchpad note.
                "scratchpad_at": node.scratchpad_at if parents[node.id] is None else None,
                # In the reading list (ADR 0060), at the root too.
                "saved_at": (
                    datetime.fromtimestamp(node.saved_at_ms / 1000, UTC)
                    if node.saved_at_ms is not None
                    and node.saved_url is not None
                    and parents[node.id] is None
                    else None
                ),
                "projected_at": datetime.now(UTC),
            }
            for node in nodes
        ]
        gone = delete(Page).where(Page.workspace_id == workspace_id)
        if rows:
            gone = gone.where(_not_among(Page.id, [node.id for node in nodes]))
        erased = list((await conn.execute(gone.returning(Page.id))).scalars())
        if erased:
            # Deleted for good: the links read from them, with their excerpts, go too
            # (#459). Links to them, read from pages that stay, are kept.
            await conn.execute(_FORGET_LINKS, {"ids": erased})
            await conn.execute(_FORGET_LINK_ORIGINS, {"ids": erased})
        # In batches: a statement takes at most 32767 parameters.
        for start in range(0, len(rows), _PROJECT_BATCH):
            stmt = insert(Page).values(rows[start : start + _PROJECT_BATCH])
            # A page never changes workspace: only update within the same workspace.
            await conn.execute(
                stmt.on_conflict_do_update(
                    index_elements=[Page.id],
                    set_={
                        key: stmt.excluded[key]
                        for key in (
                            "kind",
                            "parent_id",
                            "position",
                            "title",
                            "icon",
                            "trashed_at",
                            "in_trash",
                            "ai_access",
                            "review_at",
                            "review_owner",
                            "scratchpad_at",
                            "saved_at",
                            "projected_at",
                        )
                    },
                    where=Page.workspace_id == stmt.excluded.workspace_id,
                )
            )
        if tags is not None:
            await self._replace_tags(conn, workspace_id, nodes, tags)

    async def _replace_tags(
        self, conn: AsyncConnection, workspace_id: UUID, nodes: list[PageNode], tags: TagIndex
    ) -> None:
        own = select(Page.id).where(Page.workspace_id == workspace_id)
        await conn.execute(delete(PageTag).where(PageTag.page_id.in_(own)))
        gone = delete(Tag).where(Tag.workspace_id == workspace_id)
        if tags.tags:
            gone = gone.where(_not_among(Tag.id, [tag.id for tag in tags.tags]))
        await conn.execute(gone)
        for start in range(0, len(tags.tags), _PROJECT_BATCH):
            stmt = insert(Tag).values(
                [
                    {"id": t.id, "workspace_id": workspace_id, "name": t.name, "color": t.color}
                    for t in tags.tags[start : start + _PROJECT_BATCH]
                ]
            )
            await conn.execute(
                stmt.on_conflict_do_update(
                    index_elements=[Tag.id],
                    set_={"name": stmt.excluded.name, "color": stmt.excluded.color},
                    where=Tag.workspace_id == stmt.excluded.workspace_id,
                )
            )
        # Only the pages of this workspace: an id already taken elsewhere is ignored.
        mine = set((await conn.execute(own)).scalars())
        links = [
            {"page_id": node.id, "tag_id": tag_id}
            for node in nodes
            if node.id in mine
            for tag_id in tags.resolve(node.tag_ids)
        ]
        for start in range(0, len(links), _PROJECT_BATCH):
            batch = links[start : start + _PROJECT_BATCH]
            await conn.execute(insert(PageTag).values(batch).on_conflict_do_nothing())

    async def get_page(self, page_id: UUID) -> Page | None:
        async with self._engine.connect() as conn:
            row = (await conn.execute(select(Page).where(Page.id == page_id))).first()
            return None if row is None else Page(**row._mapping)

    async def reviews_due(self, day: date) -> list[Page]:
        """Pages out of the trash whose review is due on or before `day`, with someone to
        remind (#113)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                select(Page).where(
                    Page.review_at <= day,
                    Page.review_owner.is_not(None),
                    ~Page.in_trash,
                )
            )
            return [Page(**row._mapping) for row in rows]

    async def scratchpad_due(self, day: date) -> list[Page]:
        """Scratchpad notes out of the trash whose reminder day is `day` or before (#413)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(Page).where(Page.scratchpad_at <= day, ~Page.in_trash))
            return [Page(**row._mapping) for row in rows]

    async def get_pages(self, page_ids: list[UUID]) -> dict[UUID, Page]:
        """The pages among `page_ids` still in a tree (trash included)."""
        if not page_ids:
            return {}
        async with self._engine.connect() as conn:
            rows = await conn.execute(select(Page).where(Page.id.in_(page_ids)))
            return {row.id: Page(**row._mapping) for row in rows}

    async def page_workspace(self, page_id: UUID) -> PageClaim | None:
        """The workspace of a page in a tree, else who owns its id (even after it left
        the tree, `page_owner`); None if neither. One query (#570)."""
        in_tree = select(Page.workspace_id, literal(0).label("rank")).where(Page.id == page_id)
        claimed = select(PageOwner.workspace_id, literal(1).label("rank")).where(
            PageOwner.page_id == page_id
        )
        both = union_all(in_tree, claimed).subquery()
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(both.c.workspace_id).order_by(both.c.rank).limit(1))
            ).first()
            return None if row is None else PageClaim(row.workspace_id)

    async def page_owner(self, page_id: UUID) -> PageClaim | None:
        """Who owns a page id, even after the page left the tree; None if nobody yet."""
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(PageOwner.workspace_id).where(PageOwner.page_id == page_id)
                )
            ).first()
            return None if row is None else PageClaim(row.workspace_id)

    async def claim_page(self, page_id: UUID, workspace_id: UUID) -> PageClaim:
        """Reserves a page id for a workspace unless someone owns it already; returns the
        owner, which stays the first one (#192)."""
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(PageOwner)
                .values(page_id=page_id, workspace_id=workspace_id)
                .on_conflict_do_nothing()
            )
            owner = (
                await conn.execute(
                    select(PageOwner.workspace_id).where(PageOwner.page_id == page_id)
                )
            ).scalar_one()
        return PageClaim(owner)

    async def claim_pages(
        self, page_ids: list[UUID], workspace_id: UUID
    ) -> dict[UUID, UUID | None]:
        """Reserves for a workspace the page ids nobody owns yet; returns the owner of each
        (the first one stays, #192). Ids read from a tree are checked against it: an entry
        keyed by another workspace's id gives that other workspace (#453)."""
        owners: dict[UUID, UUID | None] = {}
        async with self._engine.begin() as conn:
            for start in range(0, len(page_ids), _CLAIM_BATCH):
                batch = page_ids[start : start + _CLAIM_BATCH]
                await conn.execute(
                    insert(PageOwner)
                    .values([{"page_id": i, "workspace_id": workspace_id} for i in batch])
                    .on_conflict_do_nothing()
                )
                rows = await conn.execute(
                    select(PageOwner.page_id, PageOwner.workspace_id).where(
                        PageOwner.page_id.in_(batch)
                    )
                )
                owners.update({row.page_id: row.workspace_id for row in rows})
        return owners

    async def claim_orphans(self, page_ids: list[UUID]) -> int:
        """Reserves for nobody the page ids not owned yet (content without a known
        workspace): no workspace can then claim them. Returns how many were reserved."""
        claimed = 0
        async with self._engine.begin() as conn:
            for start in range(0, len(page_ids), _CLAIM_BATCH):
                batch = page_ids[start : start + _CLAIM_BATCH]
                result = await conn.execute(
                    insert(PageOwner)
                    .values([{"page_id": i, "workspace_id": None} for i in batch])
                    .on_conflict_do_nothing()
                    .returning(PageOwner.page_id)
                )
                claimed += len(result.all())
        return claimed

    async def list_tags(self, workspace_id: UUID) -> list[TagInfo]:
        """Tags of a workspace, with the number of pages outside the trash that carry them."""
        count = (
            select(func.count())
            .select_from(PageTag)
            .join(Page, Page.id == PageTag.page_id)
            .where(PageTag.tag_id == Tag.id, ~Page.in_trash)
            .scalar_subquery()
        )
        async with self._engine.connect() as conn:
            result = await conn.execute(
                select(Tag.id, Tag.name, Tag.color, count)
                .where(Tag.workspace_id == workspace_id)
                .order_by(func.lower(Tag.name), Tag.id)
            )
            return [TagInfo(*row) for row in result]

    async def page_tags(self, workspace_id: UUID) -> dict[UUID, list[UUID]]:
        async with self._engine.connect() as conn:
            result = await conn.execute(
                select(PageTag.page_id, PageTag.tag_id)
                .join(Tag, Tag.id == PageTag.tag_id)
                .where(Tag.workspace_id == workspace_id)
            )
            found: dict[UUID, list[UUID]] = {}
            for page_id, tag_id in result:
                found.setdefault(page_id, []).append(tag_id)
            return found

    async def all_page_ids(self) -> list[UUID]:
        """All pages and folders of the instance, trash included."""
        async with self._engine.connect() as conn:
            return list((await conn.execute(select(Page.id))).scalars())

    async def reserve_page_ids(self, workspace_id: UUID) -> list[UUID]:
        """Every page id the workspace holds or once held, content of synced blocks
        included, each reserved to it for good: they stay so once the workspace is erased."""
        async with self._engine.begin() as conn:
            await conn.execute(
                insert(PageOwner)
                .from_select(
                    ["page_id", "workspace_id"],
                    select(Page.id, Page.workspace_id).where(Page.workspace_id == workspace_id),
                )
                .on_conflict_do_nothing()
            )
            rows = await conn.execute(
                select(PageOwner.page_id).where(PageOwner.workspace_id == workspace_id)
            )
            return list(rows.scalars())

    async def list_pages(self, workspace_id: UUID, *, synced: bool = False) -> list[Page]:
        """Items of a workspace's tree. The contents of synced blocks are left out, unless
        `synced`: they then come last."""
        async with self._engine.connect() as conn:
            result = await conn.execute(
                select(Page)
                .where(
                    Page.workspace_id == workspace_id,
                    true() if synced else Page.kind != SYNCED_KIND,
                )
                # Fractional order keys: byte-by-byte comparison, not linguistic.
                .order_by(Page.kind == SYNCED_KIND, Page.position.collate("C"), Page.id)
            )
            return [Page(**row._mapping) for row in result]


class TreeProjector:
    """Computes a workspace's projection again shortly after each change of its tree.

    Bursts of updates (typing a title) are grouped: a single write per workspace and per
    window of `delay` seconds.
    """

    def __init__(self, service: DocumentService, delay: float = 0.3) -> None:
        self._service = service
        self._debouncer = Debouncer[UUID, Doc[Any]](self._project, delay)

    @property
    def on_projected(self) -> Callable[[UUID], Awaitable[None]] | None:
        """Called after each projection written (to evaluate pending rights again, for
        example), outside the pending work: it may call `flush`."""
        return self._debouncer.then

    @on_projected.setter
    def on_projected(self, callback: Callable[[UUID], Awaitable[None]] | None) -> None:
        self._debouncer.then = callback

    def notify(self, workspace_id: UUID, doc: Doc[Any]) -> None:
        self._debouncer.put(workspace_id, doc)

    async def _project(self, workspace_id: UUID, doc: Doc[Any]) -> bool:
        # Synchronous read: no update can come in between.
        nodes = projected_nodes(doc)
        tags = read_tags(doc)
        try:
            await self._service.replace_tree(workspace_id, nodes, tags)
        except Exception:
            logger.exception("projection of the tree of workspace %s failed", workspace_id)
            return False
        return True

    def pending(self, workspace_id: UUID) -> bool:
        return self._debouncer.scheduled(workspace_id)

    async def settle(self, workspace_id: UUID) -> None:
        """Waits until the changes of this tree known so far are projected."""
        await self._debouncer.settle(workspace_id)

    async def flush(self) -> None:
        """Waits for the pending projections (process shutdown, tests)."""
        await self._debouncer.flush()
