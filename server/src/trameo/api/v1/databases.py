"""Databases (#17, ADR 0023): read the columns and rows of a database, add, change or
trash a row. Writes go through the sync hub, like a device's: open clients see them at
once, and they are stamped with the account (ADR 0022)."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Response, status
from pycrdt import Doc
from pydantic import BaseModel, Field

from trameo.access import Action
from trameo.api.bootstrap import Services
from trameo.api.errors import ApiError
from trameo.api.security import CurrentUser, ServicesDep
from trameo.api.v1.pages import page_access
from trameo.core.page_width import DEFAULT_PAGE_WIDTH
from trameo.core.pause import Pause
from trameo.core.token_scope import for_model
from trameo.documents.linked import load_linked
from trameo.documents.models import Page
from trameo.documents.properties import (
    COMPUTED_TYPES,
    MAX_TIME_MS,
    LinkedColumns,
    PropertyDef,
    ValueReader,
    database_columns,
)
from trameo.documents.rows import (
    Row,
    RowError,
    RowUpdates,
    add_row,
    database_rows,
    read_row,
    trash_row,
    update_row,
)
from trameo.documents.tree import tree_of
from trameo.identity import SessionUser
from trameo.jobs.reading import workspace_loader
from trameo.workspaces import root_doc_id

router = APIRouter(prefix="/databases", tags=["databases"])


class OptionOut(BaseModel):
    id: str
    name: str
    color: str


class ColumnOut(BaseModel):
    id: str
    name: str
    type: str
    # Read from the row (created / edited, ADR 0022): never written.
    computed: bool
    required: bool
    # Person column limited to one person.
    single: bool
    number_format: str
    options: list[OptionOut]
    rollup_type: str | None = Field(
        default=None,
        description="Rollup (#417): type of its values, `number`, `date` or `text`.",
    )
    rollup_error: str | None = Field(
        default=None,
        description=(
            "Rollup in error, without values: `relation`, `column`, `type`, `cycle` or `function`."
        ),
    )

    @classmethod
    def of(cls, prop: PropertyDef) -> ColumnOut:
        return cls(
            id=prop.id,
            name=prop.name,
            type=prop.type,
            computed=prop.type in COMPUTED_TYPES,
            required=prop.required,
            single=prop.single,
            number_format=prop.number_format,
            options=[OptionOut(id=o.id, name=o.name, color=o.color) for o in prop.options],
            rollup_type=prop.rollup_type,
            rollup_error=prop.rollup_error,
        )


def _time(ms: float | None) -> datetime | None:
    # Written by devices: a date Python cannot hold is left out, not an error.
    if ms is None or not 0 <= ms <= MAX_TIME_MS:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


class RowOut(BaseModel):
    id: UUID
    title: str
    icon: str | None
    created_at: datetime | None
    created_by: str | None
    edited_at: datetime | None
    edited_by: str | None
    values: dict[str, Any] = Field(
        description=(
            "Column id → value: text, number, boolean, {start, end?} (`AAAA-MM-JJ` or "
            "`AAAA-MM-JJTHH:MMZ`), option id (select), option ids (multiSelect), account ids "
            "(person and authors), [{fileId|url, name}] (files), a number, a date {start, end?} or "
            "a text as `rollup_type` says (rollup). Empty cells are absent."
        )
    )

    @classmethod
    def of(cls, row: Row) -> RowOut:
        return cls(
            id=row.id,
            title=row.title,
            icon=row.icon,
            created_at=_time(row.created_at_ms),
            created_by=row.created_by,
            edited_at=_time(row.edited_at_ms),
            edited_by=row.edited_by,
            values=row.values,
        )


class DatabaseOut(BaseModel):
    id: UUID
    workspace_id: UUID
    title: str
    columns: list[ColumnOut]
    rows: list[RowOut]


class RowIn(BaseModel):
    title: str = Field(default="", max_length=500)
    values: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Column id or name → value, in the format of `RowOut.values`; a select takes an "
            "option id or name (a new name adds the option); files take links {url, name}; "
            "null empties the cell. Computed columns cannot be written."
        ),
    )


class RowPatch(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    values: dict[str, Any] | None = None


async def _database(
    services: Services, user: SessionUser, database_id: UUID, action: Action
) -> Page:
    missing = ApiError(status.HTTP_404_NOT_FOUND, "database_not_found", "Database not found")
    page, _ = await page_access(
        services, user, database_id, action, kind="database", missing=missing
    )
    return page


async def _members(services: Services, workspace_id: UUID) -> set[str]:
    return {str(m.user_id) for m in await services.access.members(workspace_id)}


async def _apply(services: Services, page: Page, updates: RowUpdates, user: SessionUser) -> None:
    # Values first: a client never sees a new row without its values.
    if updates.db is not None:
        await services.hub.apply_server_update(str(page.id), updates.db, user)
    if updates.root is not None:
        await services.hub.apply_server_update(
            root_doc_id(page.workspace_id), updates.root, user, item=page.id
        )


async def _linked(services: Services, page: Page, root: Doc[Any], db: Doc[Any]) -> LinkedColumns:
    """The reverse relations (#416) and rollups (#417) of a database, the databases they
    read loaded as stored."""

    async def load_any(doc_id: str) -> Doc[Any]:
        return (await services.store.load(doc_id)).doc

    # The databases read are named by the root document: only the workspace's own (#480).
    load = workspace_loader(services.documents, load_any, page.workspace_id)

    people = await services.people(page.workspace_id)
    return await load_linked(root, page.id, db, load, people)


async def _tree(services: Services, page: Page) -> Doc[Any]:
    """The tree of the database's workspace; for a model (MCP server), only the pages it
    may read: relations and rollups then leave the others out (#705)."""
    root = (await services.store.load(root_doc_id(page.workspace_id))).doc
    if not for_model():
        return root
    pages = await services.documents.list_pages(page.workspace_id)
    return tree_of(root, {p.id for p in pages if p.ai_access == "all"})


async def _row(services: Services, page: Page, row_id: UUID) -> RowOut:
    root = await _tree(services, page)
    db = await services.store.load(str(page.id))
    node = next((n for n in database_rows(root, page.id) if n.id == row_id), None)
    if node is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, "row_not_found", "Row not found in this database")
    linked = await _linked(services, page, root, db.doc)
    return RowOut.of(read_row(root, db.doc, node, linked))


@router.get(
    "/{database_id}",
    operation_id="getDatabase",
    responses={404: {"description": "unknown item, or not a database"}},
)
async def get_database(database_id: UUID, services: ServicesDep, user: CurrentUser) -> DatabaseOut:
    """Columns and rows of a database, in their order; trashed rows left out."""
    page = await _database(services, user, database_id, "read")
    root = await _tree(services, page)
    db = await services.store.load(str(database_id))
    linked = await _linked(services, page, root, db.doc)
    columns = database_columns(db.doc, linked)
    reader = ValueReader(columns)
    rows = []
    pause = Pause()
    for node in database_rows(root, database_id):
        await pause()
        rows.append(RowOut.of(read_row(root, db.doc, node, linked, reader)))
    return DatabaseOut(
        id=page.id,
        workspace_id=page.workspace_id,
        title=page.title,
        columns=[ColumnOut.of(p) for p in columns],
        rows=rows,
    )


@router.post(
    "/{database_id}/rows",
    operation_id="addDatabaseRow",
    status_code=201,
    responses={
        404: {"description": "unknown database"},
        422: {"description": "unknown column, invalid value or required value missing"},
    },
)
async def add_database_row(
    database_id: UUID, body: RowIn, services: ServicesDep, user: CurrentUser
) -> RowOut:
    """A new row at the end of the database."""
    page = await _database(services, user, database_id, "write")
    root = await services.store.load(root_doc_id(page.workspace_id))
    db = await services.store.load(str(database_id))
    members = await _members(services, page.workspace_id)
    workspace = await services.workspaces.get(page.workspace_id)
    try:
        updates = add_row(
            root.doc,
            db.doc,
            database_id,
            body.title,
            body.values,
            user.user.id,
            members,
            workspace.default_page_width if workspace else DEFAULT_PAGE_WIDTH,
        )
    except RowError as exc:
        raise ApiError.of(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc
    await _apply(services, page, updates, user)
    await services.projector.flush()
    return await _row(services, page, updates.row_id)


@router.patch(
    "/{database_id}/rows/{row_id}",
    operation_id="updateDatabaseRow",
    responses={
        404: {"description": "unknown database or row"},
        422: {"description": "unknown column, invalid value or required value emptied"},
    },
)
async def update_database_row(
    database_id: UUID, row_id: UUID, body: RowPatch, services: ServicesDep, user: CurrentUser
) -> RowOut:
    """Changes the title and the given values; other cells are kept."""
    page = await _database(services, user, database_id, "write")
    root = await services.store.load(root_doc_id(page.workspace_id))
    db = await services.store.load(str(database_id))
    if all(n.id != row_id for n in database_rows(root.doc, database_id)):
        raise ApiError(status.HTTP_404_NOT_FOUND, "row_not_found", "Row not found in this database")
    members = await _members(services, page.workspace_id)
    try:
        updates = update_row(
            root.doc, db.doc, row_id, body.title, body.values, user.user.id, members
        )
    except RowError as exc:
        raise ApiError.of(status.HTTP_422_UNPROCESSABLE_CONTENT, exc) from exc
    await _apply(services, page, updates, user)
    await services.projector.flush()
    return await _row(services, page, row_id)


@router.delete(
    "/{database_id}/rows/{row_id}",
    operation_id="trashDatabaseRow",
    status_code=204,
    responses={404: {"description": "unknown database or row"}},
)
async def trash_database_row(
    database_id: UUID, row_id: UUID, services: ServicesDep, user: CurrentUser
) -> Response:
    """Puts a row in the trash, where it can be restored."""
    page = await _database(services, user, database_id, "write")
    root = await services.store.load(root_doc_id(page.workspace_id))
    if all(n.id != row_id for n in database_rows(root.doc, database_id)):
        raise ApiError(status.HTTP_404_NOT_FOUND, "row_not_found", "Row not found in this database")
    update = trash_row(root.doc, row_id)
    if update is not None:
        await services.hub.apply_server_update(
            root_doc_id(page.workspace_id), update, user, item=row_id
        )
        await services.projector.flush()
    return Response(status_code=204)
