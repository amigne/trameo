"""Open tasks of a workspace (#93), for the list block that shows them."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query
from pycrdt import Doc
from pydantic import BaseModel

from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.workspaces import require
from trameo.documents.page_lists import DEFAULT_LIMIT, MAX_LIMIT, open_tasks
from trameo.jobs.reading import workspace_loader
from trameo.workspaces import root_doc_id

router = APIRouter(tags=["pages"])


class OpenTaskOut(BaseModel):
    page_id: UUID
    page_title: str
    text: str
    """Text of the first line of the task."""
    due: str | None
    """Due date, `YYYY-MM-DD`."""
    assignee: str | None


class OpenTasksOut(BaseModel):
    tasks: list[OpenTaskOut]


@router.get("/workspaces/{workspace_id}/tasks", operation_id="listOpenTasks")
async def list_open_tasks(
    workspace_id: UUID,
    services: ServicesDep,
    user: CurrentUser,
    page_id: Annotated[UUID | None, Query(description="Only the pages under this one.")] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> OpenTasksOut:
    """Open tasks (neither checked nor cancelled) of the workspace's pages, those changed
    last first; trash and templates are left out."""
    await require(services, user, workspace_id, "read")

    async def load_any(doc_id: str) -> Doc[Any]:
        return (await services.store.load(doc_id)).doc

    root = await load_any(root_doc_id(workspace_id))
    load = workspace_loader(services.documents, load_any, workspace_id)
    found = await open_tasks(root, load, scope=page_id, limit=limit)
    return OpenTasksOut(
        tasks=[
            OpenTaskOut(
                page_id=t.page_id,
                page_title=t.page_title,
                text=t.text,
                due=t.due,
                assignee=t.assignee,
            )
            for t in found
        ]
    )
