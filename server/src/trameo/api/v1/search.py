"""Full-text search of pages (ADR 0021), in the workspaces the person may read.

The index follows the Yjs documents a few seconds behind: a page typed just now may not be
found yet. The client also searches the titles it holds, which covers that gap and offline
use.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel

from trameo.access import allows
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
