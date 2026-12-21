"""Pages under a trashed ancestor are in the trash too (#549): the projected `in_trash`
flag, and what search, reviews and tags leave out."""

from datetime import date
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import Account
from tests.test_api import AFTER_0008, HEAD, _upgrade
from trameo.documents.tree import PageNode, TagIndex, TagNode, effective_parents, in_trash


def _node(
    page_id: UUID, parent: UUID | None, title: str, *, trashed: bool = False, **extra: object
) -> PageNode:
    return PageNode(page_id, parent, "a", title, None, 1.0 if trashed else None, **extra)  # type: ignore[arg-type]


def test_in_trash_follows_the_ancestors() -> None:
    top, folder, child, grandchild, other = (uuid4() for _ in range(5))
    nodes = [
        _node(top, None, "Top"),
        _node(folder, top, "Folder", trashed=True),
        _node(child, folder, "Child"),
        _node(grandchild, child, "Grandchild"),
        _node(other, top, "Other"),
    ]
    assert in_trash(nodes, effective_parents(nodes)) == {folder, child, grandchild}


async def test_children_of_a_trashed_page_are_left_out(app: FastAPI, alice: Account) -> None:
    services = app.state.services
    workspace = UUID(alice.workspace_id)
    folder, child, kept = uuid4(), uuid4(), uuid4()
    tag = uuid4()
    today = date.today()
    owner = UUID(alice.user_id)
    nodes = [
        _node(folder, None, "Archives", trashed=True),
        _node(child, folder, "Zanzibar caché", tag_ids=(tag,), review_at=today, review_owner=owner),
        _node(kept, None, "Zanzibar visible", tag_ids=(tag,), review_at=today, review_owner=owner),
    ]
    tags = TagIndex([TagNode(tag, "Voyage", "blue")], {tag: tag})
    await services.documents.replace_tree(workspace, nodes, tags)
    try:
        pages = await services.documents.get_pages([folder, child, kept])
        assert [pages[p].in_trash for p in (folder, child, kept)] == [True, True, False]
        hits = await services.search.search("Zanzibar", [workspace])
        assert [hit.title for hit in hits] == ["Zanzibar visible"]
        reminded = {page.id for page in await services.documents.reviews_due(today)}
        assert kept in reminded
        assert child not in reminded
        [listed] = [t for t in await services.documents.list_tags(workspace) if t.id == tag]
        assert listed.pages == 1
    finally:
        # Reviews are read for the whole instance: none left for the other tests.
        await services.documents.replace_tree(workspace, [], TagIndex([]))


@pytest.mark.db
async def test_migration_fills_in_trash(app: FastAPI, alice: Account, migrated: str) -> None:
    services = app.state.services
    workspace = UUID(alice.workspace_id)
    folder, child = uuid4(), uuid4()
    nodes = [_node(folder, None, "Archives", trashed=True), _node(child, folder, "Dedans")]
    await services.documents.replace_tree(workspace, nodes)
    engine = create_async_engine(migrated)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE alembic_version SET version_num = '0008_scratchpad_and_links'")
            )
            for statement in AFTER_0008:
                await conn.execute(text(statement))
        await _upgrade(migrated)
        async with engine.connect() as conn:
            version = (
                await conn.execute(text("SELECT version_num FROM alembic_version"))
            ).scalar_one()
            flags = (
                await conn.execute(
                    text("SELECT in_trash FROM pages WHERE id IN (:a, :b)"),
                    {"a": folder, "b": child},
                )
            ).scalars()
            assert (version, list(flags)) == (HEAD, [True, True])
    finally:
        await engine.dispose()
        await services.documents.replace_tree(workspace, [], TagIndex([]))
