"""Index by meaning of the pages (ADR 0033): chunks of their text, their embeddings, and the
hybrid query (closest vectors and full-text rank, merged by reciprocal rank fusion).

The text comes from `page_search` (ADR 0021). The embeddings are computed elsewhere (the
`worker`, with an AI key): this module stores and searches them, and knows no provider.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.search.service import query_words

CHUNK_CHARS = 1200
OVERLAP_CHARS = 150
MAX_CHUNKS = 64
# Constant of reciprocal rank fusion: 1 / (RRF_K + rank).
RRF_K = 60
POOL = 40

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def _pieces(text: str) -> list[str]:
    """The text cut on paragraphs, then lines, then sentences, then words, so that no piece
    is longer than a chunk."""
    out: list[str] = []

    def split(part: str, seps: Sequence[str | re.Pattern[str]]) -> None:
        part = part.strip()
        if not part:
            return
        if len(part) <= CHUNK_CHARS:
            out.append(part)
            return
        if not seps:
            out.extend(part[i : i + CHUNK_CHARS] for i in range(0, len(part), CHUNK_CHARS))
            return
        sep, rest = seps[0], seps[1:]
        parts = sep.split(part) if isinstance(sep, re.Pattern) else part.split(sep)
        if len(parts) == 1:
            split(part, rest)
            return
        for piece in parts:
            split(piece, rest)

    split(text, ["\n\n", "\n", _SENTENCE_END, " "])
    return out


def chunk_text(text: str) -> list[str]:
    """Chunks of about `CHUNK_CHARS` characters, overlapping by about `OVERLAP_CHARS`, at most
    `MAX_CHUNKS`: the end of a very long page is left out."""
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for piece in _pieces(text):
        if current and size + len(piece) + 1 > CHUNK_CHARS:
            chunks.append("\n".join(current))
            if len(chunks) >= MAX_CHUNKS:
                return chunks
            # The overlap: the last pieces of the chunk, while short enough.
            tail: list[str] = []
            kept = 0
            for previous in reversed(current):
                if kept + len(previous) > OVERLAP_CHARS:
                    break
                tail.insert(0, previous)
                kept += len(previous) + 1
            current, size = tail, kept
        current.append(piece)
        size += len(piece) + 1
    if current and len(chunks) < MAX_CHUNKS:
        chunks.append("\n".join(current))
    return chunks


def page_text(props: str, row_props: str, body: str) -> str:
    """The text of a page to embed: its values first, then its content."""
    return "\n\n".join(part.strip() for part in (row_props, props, body) if part.strip())


# Characters of a title, and of the titles of the parents, embedded with each chunk.
MAX_LABEL = 300
PATH_SEPARATOR = " › "


def page_label(title: str, path: str = "") -> str:
    """A page with the titles of its parents: "Services › AFFiNE › Installation". Many pages
    share a title ("Installation", "Notes"); their parents tell them apart."""
    title = title.strip()
    path = path.strip()
    return f"{path}{PATH_SEPARATOR}{title}" if path and title else path or title


def embedding_input(title: str, chunk: str, path: str = "") -> str:
    """What is embedded for a chunk: the title of its page and of its parents first, so that
    a passage keeps the subject of its page (the nearest parents of a long path)."""
    label = page_label(title.strip()[:MAX_LABEL], path.strip()[-MAX_LABEL:])
    return f"{label}\n\n{chunk}" if label else chunk


def model_tag(key_id: object, model: str) -> str:
    """The model of the stored vectors: a key and its model (two keys may serve different
    models under the same name, self-hosted ones above all)."""
    return f"{key_id}:{model}"


def vector_literal(vector: Sequence[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in vector) + "]"


@dataclass(frozen=True, slots=True)
class PendingPage:
    page_id: UUID
    title: str
    text: str
    source_hash: str
    path: str = ""


@dataclass(frozen=True, slots=True)
class Passage:
    page_id: UUID
    workspace_id: UUID
    title: str
    icon: str | None
    kind: str
    parent_id: UUID | None
    chunk: int
    content: str
    score: float
    path: str = ""


@dataclass(frozen=True, slots=True)
class IndexStatus:
    indexed: int
    pending: int
    chunks: int


# The titles of the parents of a page, from the root: "Services › AFFiNE". Joined as `a`.
_PATH = """
    LEFT JOIN LATERAL (
      WITH RECURSIVE up(id, parent_id, title, depth) AS (
        SELECT q.id, q.parent_id, q.title, 0 FROM pages q WHERE q.id = p.parent_id
        UNION ALL
        SELECT q.id, q.parent_id, q.title, up.depth + 1
        FROM pages q JOIN up ON q.id = up.parent_id
        WHERE up.depth < 16
      )
      SELECT coalesce(
        string_agg(nullif(btrim(up.title), ''), ' › ' ORDER BY up.depth DESC), ''
      ) AS path
      FROM up
    ) a ON true
"""

# The hash of what a page is embedded from (its parents included: moving a page changes
# its passages); the same expression in both queries below.
_HASH = (
    "md5(a.path || chr(31) || p.title || chr(31) || s.props || chr(31) || s.row_props"
    " || chr(31) || s.body)"
)

# Pages to index: in the tree, with their content read, neither trashed nor templates nor
# synced contents, in a live workspace where AI is on.
_INDEXABLE = (
    """
    FROM pages p
    JOIN page_search s ON s.page_id = p.id
    JOIN workspaces w ON w.id = p.workspace_id
    """
    + _PATH
    + """
    WHERE NOT p.in_trash
      AND p.kind <> 'synced'
      AND NOT s.template
      AND s.body_indexed_at IS NOT NULL
      AND w.deleted_at IS NULL
      AND NOT (p.workspace_id = ANY(CAST(:excluded AS uuid[])))
      AND (p.ai_access = 'all' OR (p.ai_access = 'local' AND :local_ok))
"""
)

# The fragments joined below are constants of this module: no value reaches the SQL text.
_PENDING = text(
    f"""
    SELECT p.id, p.title, a.path, s.props, s.row_props, s.body, {_HASH} AS source_hash
    {_INDEXABLE}
      AND (CAST(:only AS uuid) IS NULL OR p.workspace_id = CAST(:only AS uuid))
      AND NOT EXISTS (
        SELECT 1 FROM page_embedding_sources e
        WHERE e.page_id = p.id AND e.model = :model AND e.source_hash = {_HASH}
      )
    ORDER BY p.id
    LIMIT :limit
    """  # noqa: S608
)

_PENDING_COUNT = text(
    f"""
    SELECT count(*) {_INDEXABLE}
      AND NOT EXISTS (
        SELECT 1 FROM page_embedding_sources e
        WHERE e.page_id = p.id AND e.model = :model AND e.source_hash = {_HASH}
      )
    """  # noqa: S608
)

# Rows of another model, or of pages that must no longer be indexed.
_STALE = """
    model <> :model OR page_id IN (
      SELECT p.id FROM pages p
      LEFT JOIN page_search s ON s.page_id = p.id
      JOIN workspaces w ON w.id = p.workspace_id
      WHERE p.in_trash
         OR p.kind = 'synced'
         OR coalesce(s.template, false)
         OR w.deleted_at IS NOT NULL
         OR p.workspace_id = ANY(CAST(:excluded AS uuid[]))
         OR p.ai_access = 'off'
         OR (p.ai_access = 'local' AND NOT :local_ok)
    )
"""

_DELETE_STALE_EMBEDDINGS = text("DELETE FROM page_embeddings WHERE " + _STALE)  # noqa: S608
_DELETE_STALE_SOURCES = text("DELETE FROM page_embedding_sources WHERE " + _STALE)  # noqa: S608

_PASSAGES = text(
    f"""
    WITH readable AS (
      SELECT p.id, p.workspace_id, p.title, p.icon, p.kind, p.parent_id
      FROM pages p
      LEFT JOIN page_search s ON s.page_id = p.id
      WHERE p.workspace_id IN :workspaces
        AND NOT p.in_trash
        AND p.kind <> 'synced'
        AND NOT coalesce(s.template, false)
        AND NOT (p.id = ANY(CAST(:exclude AS uuid[])))
        AND p.ai_access = ANY(CAST(:levels AS text[]))
    ),
    vec AS (
      SELECT e.page_id, e.chunk,
             row_number() OVER (
               ORDER BY e.embedding <=> CAST(CAST(:vector AS text) AS vector)
             ) AS rank
      FROM page_embeddings e JOIN readable r ON r.id = e.page_id
      WHERE :has_vector AND e.model = :model AND vector_dims(e.embedding) = :dims
      ORDER BY e.embedding <=> CAST(CAST(:vector AS text) AS vector)
      LIMIT :pool
    ),
    lex AS (
      SELECT e.page_id, e.chunk,
             row_number() OVER (ORDER BY ts_rank_cd(e.tsv, q.query) DESC) AS rank
      FROM page_embeddings e
      JOIN readable r ON r.id = e.page_id,
      to_tsquery('trameo_fr', :tsquery) AS q(query)
      WHERE :has_words AND e.model = :model AND e.tsv @@ q.query
      ORDER BY ts_rank_cd(e.tsv, q.query) DESC
      LIMIT :pool
    ),
    fused AS (
      SELECT page_id, chunk, sum(1.0 / (:rrf + rank)) AS score
      FROM (SELECT * FROM vec UNION ALL SELECT * FROM lex) AS found
      GROUP BY page_id, chunk
    )
    SELECT f.page_id, f.chunk, f.score, e.content,
           r.workspace_id, r.title, r.icon, r.kind, r.parent_id, a.path
    FROM fused f
    JOIN page_embeddings e ON e.page_id = f.page_id AND e.chunk = f.chunk
    JOIN readable r ON r.id = f.page_id
    JOIN pages p ON p.id = f.page_id
    {_PATH}
    ORDER BY f.score DESC, f.page_id, f.chunk
    LIMIT :limit
    """  # noqa: S608
).bindparams(bindparam("workspaces", expanding=True))


def _ids(values: Iterable[UUID]) -> list[str]:
    return [str(v) for v in values]


class SemanticIndex:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def pending(
        self,
        model: str,
        excluded: Iterable[UUID] = (),
        limit: int = 16,
        only: UUID | None = None,
        local_ok: bool = False,
    ) -> list[PendingPage]:
        """Pages whose text or model changed since they were embedded; of the workspace
        `only` if given. Pages restricted to local models only when `local_ok` (#112)."""
        async with self._engine.connect() as conn:
            rows = await conn.execute(
                _PENDING,
                {
                    "model": model,
                    "excluded": _ids(excluded),
                    "limit": limit,
                    "only": None if only is None else str(only),
                    "local_ok": local_ok,
                },
            )
            return [
                PendingPage(
                    row.id,
                    row.title,
                    page_text(row.props, row.row_props, row.body),
                    row.source_hash,
                    row.path,
                )
                for row in rows
            ]

    async def write(
        self,
        page_id: UUID,
        model: str,
        source_hash: str,
        chunks: Sequence[tuple[str, Sequence[float]]],
    ) -> None:
        """The chunks of a page and their vectors, replacing the earlier ones."""
        async with self._engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM page_embeddings WHERE page_id = :page_id"), {"page_id": page_id}
            )
            if chunks:
                await conn.execute(
                    text(
                        """
                        INSERT INTO page_embeddings (page_id, chunk, model, content, embedding)
                        SELECT p.id, :chunk, :model, :content,
                               CAST(CAST(:embedding AS text) AS vector)
                        FROM pages p WHERE p.id = :page_id
                        """
                    ),
                    [
                        {
                            "page_id": page_id,
                            "chunk": index,
                            "model": model,
                            "content": content,
                            "embedding": vector_literal(vector),
                        }
                        for index, (content, vector) in enumerate(chunks)
                    ],
                )
            await conn.execute(
                text(
                    """
                    INSERT INTO page_embedding_sources (page_id, model, source_hash)
                    SELECT p.id, :model, :hash FROM pages p WHERE p.id = :page_id
                    ON CONFLICT (page_id) DO UPDATE
                      SET model = excluded.model, source_hash = excluded.source_hash,
                          embedded_at = now()
                    """
                ),
                {"page_id": page_id, "model": model, "hash": source_hash},
            )

    async def cleanup(
        self, model: str, excluded: Iterable[UUID] = (), local_ok: bool = False
    ) -> int:
        """Removes the rows of another model, and of pages that must no longer be indexed
        (trashed, templates, deleted workspaces, workspaces where AI is off, pages AI may
        not read with this model, #112)."""
        params = {"model": model, "excluded": _ids(excluded), "local_ok": local_ok}
        async with self._engine.begin() as conn:
            removed = await conn.execute(_DELETE_STALE_EMBEDDINGS, params)
            await conn.execute(_DELETE_STALE_SOURCES, params)
        return removed.rowcount or 0

    async def clear(self) -> None:
        """Removes the whole index (no embedding model any more)."""
        async with self._engine.begin() as conn:
            await conn.execute(text("DELETE FROM page_embeddings"))
            await conn.execute(text("DELETE FROM page_embedding_sources"))

    async def status(
        self, model: str, excluded: Iterable[UUID] = (), local_ok: bool = False
    ) -> IndexStatus:
        params = {"model": model, "excluded": _ids(excluded), "local_ok": local_ok}
        async with self._engine.connect() as conn:
            pending = await conn.scalar(_PENDING_COUNT, params)
            indexed = await conn.scalar(
                text("SELECT count(*) FROM page_embedding_sources WHERE model = :model"), params
            )
            chunks = await conn.scalar(
                text("SELECT count(*) FROM page_embeddings WHERE model = :model"), params
            )
        return IndexStatus(int(indexed or 0), int(pending or 0), int(chunks or 0))

    async def passages(
        self,
        *,
        model: str,
        vector: Sequence[float] | None,
        query: str,
        workspaces: Iterable[UUID],
        exclude: Iterable[UUID] = (),
        limit: int = 12,
        levels: Iterable[str] = ("all", "local", "off"),
    ) -> list[Passage]:
        """The chunks closest to a question, in the workspaces given (those the person can
        read), best first: closest vectors and best full-text ranks, merged."""
        ids = list(workspaces)
        words = query_words(query)
        if not ids or (vector is None and not words):
            return []
        params = {
            "workspaces": ids,
            "exclude": _ids(exclude),
            "levels": list(levels),
            "model": model,
            "has_vector": vector is not None,
            "vector": vector_literal(vector) if vector is not None else "[0]",
            "dims": len(vector) if vector is not None else 0,
            "has_words": bool(words),
            "tsquery": " | ".join(words) if words else "x",
            "pool": POOL,
            "rrf": RRF_K,
            "limit": limit,
        }
        async with self._engine.connect() as conn:
            rows = await conn.execute(_PASSAGES, params)
            return [
                Passage(
                    page_id=row.page_id,
                    workspace_id=row.workspace_id,
                    title=row.title,
                    icon=row.icon,
                    kind=row.kind,
                    parent_id=row.parent_id,
                    chunk=row.chunk,
                    content=row.content,
                    score=float(row.score),
                    path=row.path,
                )
                for row in rows
            ]
