"""Full-text search of pages (ADR 0021), in the workspaces the person may read, and search
by meaning (ADR 0033) when an administrator turned it on.

The index follows the Yjs documents a few seconds behind: a page typed just now may not be
found yet. The client also searches the titles it holds, which covers that gap and offline
use.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from trameo.access import allows
from trameo.api import ai_context
from trameo.api.security import CurrentUser, ServicesDep
from trameo.search import MARK_END, MARK_START

router = APIRouter(tags=["search"])


class SearchHitOut(BaseModel):
    id: UUID
    workspace_id: UUID
    title: str
    icon: str | None
    kind: str
    parent_id: UUID | None
    snippet: str
    """Text around the matched words; each match is between `mark_start` and `mark_end`."""
    score: float


class SearchOut(BaseModel):
    hits: list[SearchHitOut]
    mark_start: str = MARK_START
    mark_end: str = MARK_END


@router.get("/search", operation_id="searchPages")
async def search_pages(
    services: ServicesDep,
    user: CurrentUser,
    q: Annotated[str, Query(max_length=200)],
    workspace_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> SearchOut:
    """Pages whose title, content, properties or tags match `q` (every word, the last one
    as a word start), best first. Trash and templates are left out."""
    readable = {
        m.workspace_id
        for m in await services.access.memberships_of(user.user.id)
        if allows(m.role, "read")
    }
    if workspace_id is not None:
        readable &= {workspace_id}
    hits = await services.search.search(q, readable, limit)
    return SearchOut(
        hits=[
            SearchHitOut(
                id=h.id,
                workspace_id=h.workspace_id,
                title=h.title,
                icon=h.icon,
                kind=h.kind,
                parent_id=h.parent_id,
                snippet=h.snippet,
                score=round(h.score, 4),
            )
            for h in hits
        ]
    )


class SemanticHitOut(BaseModel):
    id: UUID
    workspace_id: UUID
    title: str
    icon: str | None
    kind: str
    parent_id: UUID | None
    snippet: str
    """The passage of the page closest to the query."""
    score: float


class SemanticOut(BaseModel):
    available: bool
    """False: no index by meaning on this instance (no embedding model, or turned off)."""
    hits: list[SemanticHitOut]


SNIPPET_CHARS = 200


@router.get("/search/semantic", operation_id="searchPagesByMeaning")
async def search_by_meaning(
    services: ServicesDep,
    user: CurrentUser,
    q: Annotated[str, Query(max_length=200)],
    workspace_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 8,
) -> SemanticOut:
    """Pages found by meaning (ADR 0033): their passages closest to `q`, merged with the
    full-text rank of the passages. Asked once typing pauses: embedding the query is a
    request on the embedding key, counted in the person's quota of that key. Trash,
    templates and workspaces where AI is off are left out."""
    settings = await services.ai.settings()
    readable = {
        m.workspace_id
        for m in await services.access.memberships_of(user.user.id)
        if allows(m.role, "read")
    }
    if workspace_id is not None:
        readable &= {workspace_id}
    readable -= await services.ai.disabled_workspaces()
    # Usage is recorded against the workspace only if the person may read it (#210).
    usage_workspace = workspace_id if workspace_id in readable else None
    query = (
        await ai_context.question(services, user, usage_workspace, q, settings)
        if q.strip()
        else None
    )
    if query is None:
        return SemanticOut(available=await ai_context.semantic_on(services, settings), hits=[])
    hits = await ai_context.page_hits(services, query, readable, limit)
    return SemanticOut(
        available=True,
        hits=[
            SemanticHitOut(
                id=h.page_id,
                workspace_id=h.workspace_id,
                title=h.title,
                icon=h.icon,
                kind=h.kind,
                parent_id=h.parent_id,
                snippet=_snippet(h.content),
                score=round(h.score, 4),
            )
            for h in hits
        ],
    )


def _snippet(text: str) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= SNIPPET_CHARS else flat[: SNIPPET_CHARS - 1].rstrip() + "…"
