"""Links between pages (#98, ADR 0056): reading them from the documents, the `page_links`
projection, and the linked pages of a page."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from pycrdt import Doc, Map, XmlFragment
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import Account, MakeAccount
from tests.test_api import HEAD, _upgrade
from trameo.blocks import write_fragment
from trameo.core.planned import PlannedColumn, PlannedValue
from trameo.documents.page_links import (
    PageLink,
    content_links,
    excerpt_around,
    page_doc_links,
    relation_links,
    root_doc_links,
)
from trameo.documents.properties import write_database
from trameo.documents.tree import CONTENT, NewItem, add_items

SELF = UUID("0193a000-0000-7000-8000-0000000000a0")
ONE = UUID("0193a000-0000-7000-8000-0000000000a1")
TWO = UUID("0193a000-0000-7000-8000-0000000000a2")
THREE = UUID("0193a000-0000-7000-8000-0000000000a3")


def _text(value: str, href: str | None = None) -> dict[str, Any]:
    node: dict[str, Any] = {"type": "text", "text": value}
    if href is not None:
        node["marks"] = [{"type": "link", "attrs": {"href": href}}]
    return node


def _page_link(page_id: UUID, title: str) -> dict[str, Any]:
    return {"type": "pageLink", "attrs": {"pageId": str(page_id), "title": title}}


def _paragraph(*inline: dict[str, Any]) -> dict[str, Any]:
    return {"type": "paragraph", "content": list(inline)}


def _doc(*blocks: dict[str, Any]) -> dict[str, Any]:
    return {"type": "doc", "content": list(blocks)}


def _page_doc(*blocks: dict[str, Any]) -> Doc[Any]:
    doc: Doc[Any] = Doc()
    write_fragment(doc.get(CONTENT, type=XmlFragment), _doc(*blocks))
    return doc


# Reading the links


def test_content_links_page_link_nodes_and_app_addresses() -> None:
    content = _doc(
        _paragraph(_text("Voir "), _page_link(ONE, "Projet"), _text(" pour le contexte.")),
        {
            "type": "bulletList",
            "content": [
                {
                    "type": "listItem",
                    "content": [
                        _paragraph(
                            _text("Le détail est "),
                            _text("ici", f"/p/{TWO}#k3x9q2ab"),
                            _text("."),
                        )
                    ],
                }
            ],
        },
        _paragraph(_text("Lien externe", "https://exemple.fr/p/nope"), _text("rien")),
        _paragraph(_text("Absolu", f"https://trameo.exemple.fr/p/{THREE}")),
    )
    assert content_links(SELF, content) == [
        PageLink(SELF, ONE, "content", "Voir Projet pour le contexte."),
        PageLink(SELF, TWO, "content", "Le détail est ici."),
        PageLink(SELF, THREE, "content", "Absolu"),
    ]


def test_self_links_left_out_and_duplicates_once() -> None:
    content = _doc(
        _paragraph(_text("Premier "), _page_link(ONE, "Projet")),
        _paragraph(_text("Moi-même", f"/p/{SELF}"), _page_link(SELF, "Ici")),
        _paragraph(_text("Second "), _text("lien", f"/p/{ONE}#titre")),
        _paragraph(_page_link(uuid4(), "x") | {"attrs": {"pageId": "pas un id"}}),
    )
    assert content_links(SELF, content) == [PageLink(SELF, ONE, "content", "Premier Projet")]


def test_excerpt_cut_around_the_link() -> None:
    before, after = "a " * 200, " z" * 200
    text_ = before + "LIEN" + after
    start = len(before)
    cut = excerpt_around(text_, start, start + 4)
    assert "LIEN" in cut
    assert cut.startswith("…")
    assert cut.endswith("…")
    assert len(cut) <= 162
    assert excerpt_around("  court   texte ", 2, 7) == "court texte"


def test_relation_links_of_pages_and_rows() -> None:
    root: Doc[Any] = Doc()
    page, base, row, target, other = (uuid4() for _ in range(5))
    add_items(
        root,
        [
            NewItem(
                page,
                "page",
                "Note",
                properties=(PlannedValue("Voir", "relation", [str(target), str(page)]),),
            ),
            NewItem(target, "page", "Cible"),
            NewItem(base, "database", "Tâches"),
            NewItem(row, "page", "Écrire", parent_id=base),
        ],
        None,
    )
    assert root_doc_links(root) == [PageLink(page, target, "relation")]

    db: Doc[Any] = Doc()
    write_database(
        db,
        [PlannedColumn("Projet", "relation"), PlannedColumn("Aussi", "relation")],
        [
            (
                row,
                [
                    PlannedValue("Projet", "relation", [str(target), str(other)]),
                    PlannedValue("Aussi", "relation", [str(target)]),
                ],
            )
        ],
    )
    assert set(relation_links(db)) == {
        PageLink(row, target, "relation"),
        PageLink(row, other, "relation"),
    }
    # A database document gives its content links and the relations of its rows.
    assert set(page_doc_links(base, db)) == set(relation_links(db))


# The projection and the endpoint


async def _write(app: FastAPI, doc_id: str, doc: Doc[Any]) -> None:
    await app.state.services.hub.apply_server_update(doc_id, doc.get_update())


async def _settle(app: FastAPI, *workspaces: str) -> None:
    """Waits for the projections. Pages written before they reached the tree are read by
    the catch-up, of the workspaces written only (#561: not every workspace of the suite)."""
    services = app.state.services
    await services.projector.flush()
    await services.link_projector.flush()
    for workspace in workspaces:
        await services.link_projector.catch_up(UUID(workspace))
    await services.link_projector.flush()


async def _links(client: httpx.AsyncClient, account: Account, page: UUID) -> dict[str, Any]:
    response = await client.get(f"/api/v1/pages/{page}/links", headers=account.headers)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def _ids(items: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(i["title"], i["kind"]) for i in items]


async def test_linked_pages_of_a_page(
    app: FastAPI, client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    app.state.services.link_projector.delay = 0.05
    bob = await make_account()
    carol = await make_account()
    hub, note, beta, alpha, trashed, base, row, elsewhere = (uuid4() for _ in range(8))
    root: Doc[Any] = Doc()
    add_items(
        root,
        [
            NewItem(hub, "page", "Accueil", icon="🏠"),
            NewItem(
                note,
                "page",
                "note",
                properties=(PlannedValue("Voir", "relation", [str(hub)]),),
            ),
            NewItem(beta, "page", "Beta"),
            NewItem(alpha, "page", "alpha"),
            NewItem(trashed, "page", "Corbeille"),
            NewItem(base, "database", "Tâches"),
            NewItem(row, "page", "Écrire", parent_id=base),
        ],
        None,
    )
    root.get("pages", type=Map)[str(trashed)]["trashedAt"] = 1.0
    await _write(app, bob.root_doc_id, root)
    # Carol's page links to Bob's: another workspace, never listed.
    other: Doc[Any] = Doc()
    add_items(other, [NewItem(elsewhere, "page", "Ailleurs")], None)
    await _write(app, carol.root_doc_id, other)
    await _write(app, str(elsewhere), _page_doc(_paragraph(_page_link(hub, "Accueil"))))

    await _write(
        app,
        str(hub),
        _page_doc(
            _paragraph(_text("Commencer par "), _page_link(beta, "Beta")),
            _paragraph(_text("puis "), _text("alpha", f"/p/{alpha}#k3x9q2ab")),
            _paragraph(_page_link(trashed, "Corbeille"), _page_link(elsewhere, "Ailleurs")),
            _paragraph(_page_link(hub, "Accueil")),
        ),
    )
    await _write(app, str(note), _page_doc(_paragraph(_text("Voir "), _page_link(hub, "Accueil"))))
    await _write(app, str(beta), _page_doc(_paragraph(_text("Retour à "), _page_link(hub, "x"))))
    await _write(app, str(trashed), _page_doc(_paragraph(_page_link(hub, "Accueil"))))
    db: Doc[Any] = Doc()
    write_database(
        db,
        [PlannedColumn("Projet", "relation")],
        [(row, [PlannedValue("Projet", "relation", [str(hub)])])],
    )
    await _write(app, str(base), db)
    await _settle(app, bob.workspace_id, carol.workspace_id)

    links = await _links(client, bob, hub)
    # By title, case ignored; the note twice (content and relation); the trash, the page
    # itself and the other workspace left out.
    assert _ids(links["incoming"]) == [
        ("Beta", "content"),
        ("Écrire", "relation"),
        ("note", "content"),
        ("note", "relation"),
    ]
    note_content = links["incoming"][2]
    assert note_content == {
        "page_id": str(note),
        "title": "note",
        "icon": None,
        "kind": "content",
        "excerpt": "Voir Accueil",
        "synced": False,
    }
    assert links["incoming"][3]["excerpt"] is None
    assert _ids(links["outgoing"]) == [("alpha", "content"), ("Beta", "content")]
    assert links["outgoing"][0]["excerpt"] == "puis alpha"

    outgoing = await _links(client, bob, note)
    assert outgoing["outgoing"] == [
        {
            "page_id": str(hub),
            "title": "Accueil",
            "icon": "🏠",
            "kind": "content",
            "excerpt": "Voir Accueil",
            "synced": False,
        },
        {
            "page_id": str(hub),
            "title": "Accueil",
            "icon": "🏠",
            "kind": "relation",
            "excerpt": None,
            "synced": False,
        },
    ]

    # The link changes with the page: Beta no longer links to the hub.
    beta_doc: Doc[Any] = Doc()
    beta_doc.apply_update((await app.state.services.load_doc(str(beta))).get_update())
    fragment = beta_doc.get(CONTENT, type=XmlFragment)
    before = beta_doc.get_state()
    with beta_doc.transaction():
        while len(fragment.children):
            del fragment.children[0]
    write_fragment(fragment, _doc(_paragraph(_text("Plus de lien"))))
    await app.state.services.hub.apply_server_update(str(beta), beta_doc.get_update(before))
    await _settle(app, bob.workspace_id, carol.workspace_id)
    links = await _links(client, bob, hub)
    assert ("Beta", "content") not in _ids(links["incoming"])
    assert _ids(links["outgoing"]) == [("alpha", "content"), ("Beta", "content")]

    # A page brought back from the trash is listed again; one moved to the trash leaves.
    restore: Doc[Any] = Doc()
    restore.apply_update((await app.state.services.load_doc(bob.root_doc_id)).get_update())
    before = restore.get_state()
    with restore.transaction():
        del restore.get("pages", type=Map)[str(trashed)]["trashedAt"]
        restore.get("pages", type=Map)[str(alpha)]["trashedAt"] = 2.0
    await app.state.services.hub.apply_server_update(bob.root_doc_id, restore.get_update(before))
    await _settle(app, bob.workspace_id, carol.workspace_id)
    links = await _links(client, bob, hub)
    assert ("Corbeille", "content") in _ids(links["incoming"])
    assert _ids(links["outgoing"]) == [("Beta", "content"), ("Corbeille", "content")]

    # Someone who cannot read the page: as if it did not exist.
    response = await client.get(f"/api/v1/pages/{hub}/links", headers=carol.headers)
    assert response.status_code == 404
    response = await client.get(f"/api/v1/pages/{uuid4()}/links", headers=bob.headers)
    assert response.status_code == 404
    # Carol's page does not list Bob's either.
    assert (await _links(client, carol, elsewhere))["outgoing"] == []


async def test_catch_up_reads_pages_never_read(
    app: FastAPI, client: httpx.AsyncClient, alice: Account, database_url: str
) -> None:
    services = app.state.services
    services.link_projector.delay = 0.05
    source, target = uuid4(), uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(source, "page", "Source"), NewItem(target, "page", "Cible")], None)
    await _write(app, alice.root_doc_id, root)
    await _write(app, str(source), _page_doc(_paragraph(_page_link(target, "Cible"))))
    await _settle(app, alice.workspace_id)
    assert _ids((await _links(client, alice, target))["incoming"]) == [("Source", "content")]

    # As after the migration: nothing read yet. The catch-up (run at startup) fills it.
    engine = create_async_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(
            text("DELETE FROM page_links WHERE workspace_id = :w"), {"w": alice.workspace_id}
        )
        await conn.execute(
            text("DELETE FROM page_link_origins WHERE workspace_id = :w"),
            {"w": alice.workspace_id},
        )
    await engine.dispose()
    assert (await _links(client, alice, target))["incoming"] == []
    assert await services.link_projector.catch_up(UUID(alice.workspace_id)) >= 3
    assert _ids((await _links(client, alice, target))["incoming"]) == [("Source", "content")]
    # Nothing left to read.
    assert await services.link_projector.catch_up(UUID(alice.workspace_id)) == 0


async def test_migration_down_and_up(app: FastAPI, migrated: str) -> None:
    await app.state.services.link_projector.flush()
    sync_url = migrated.replace("postgresql+asyncpg://", "postgresql+psycopg://", 1)

    def downgrade() -> list[str]:
        from alembic import command

        from trameo.db.migrate import alembic_config

        engine = create_engine(sync_url)
        try:
            with engine.connect() as conn:
                cfg = alembic_config(sync_url)
                cfg.attributes["connection"] = conn
                command.downgrade(cfg, "0007_notifications_automations")
                conn.commit()
                return list(
                    conn.execute(
                        text("SELECT tablename FROM pg_tables WHERE tablename LIKE 'page_link%'")
                    ).scalars()
                )
        finally:
            engine.dispose()

    assert await asyncio.to_thread(downgrade) == []
    await _upgrade(migrated)
    engine = create_async_engine(migrated)
    async with engine.connect() as conn:
        version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
        tables = set(
            (
                await conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE tablename LIKE 'page_link%'")
                )
            ).scalars()
        )
    await engine.dispose()
    assert version == HEAD
    assert tables == {"page_links", "page_link_origins"}


async def test_relations_written_in_another_workspace_are_not_listed(
    app: FastAPI, client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    """#457: a "row" of Carol's database keyed by Bob's page never links Bob's pages."""
    app.state.services.link_projector.delay = 0.05
    bob = await make_account()
    carol = await make_account()
    hub, beta, base = uuid4(), uuid4(), uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(hub, "page", "Accueil"), NewItem(beta, "page", "Beta")], None)
    await _write(app, bob.root_doc_id, root)
    other: Doc[Any] = Doc()
    add_items(other, [NewItem(base, "database", "Forged")], None)
    await _write(app, carol.root_doc_id, other)
    db: Doc[Any] = Doc()
    write_database(
        db,
        [PlannedColumn("Projet", "relation")],
        [(beta, [PlannedValue("Projet", "relation", [str(hub)])])],
    )
    await _write(app, str(base), db)
    await _settle(app, bob.workspace_id, carol.workspace_id)

    assert (await _links(client, bob, hub))["incoming"] == []
    assert (await _links(client, bob, beta))["outgoing"] == []
    graph = await client.get(f"/api/v1/workspaces/{bob.workspace_id}/graph", headers=bob.headers)
    assert graph.status_code == 200, graph.text
    assert graph.json()["edges"] == []


async def test_pages_under_a_trashed_parent_are_not_listed(
    app: FastAPI, client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    """#458: a page whose parent (or an ancestor) is in the trash is in the trash too."""
    app.state.services.link_projector.delay = 0.05
    bob = await make_account()
    hub, folder, inner, deeper, kept = uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
    root: Doc[Any] = Doc()
    add_items(
        root,
        [
            NewItem(hub, "page", "Accueil"),
            NewItem(folder, "page", "Archives"),
            NewItem(inner, "page", "Dedans", parent_id=folder),
            NewItem(deeper, "page", "Plus bas", parent_id=inner),
            NewItem(kept, "page", "Gardée"),
        ],
        None,
    )
    root.get("pages", type=Map)[str(folder)]["trashedAt"] = 1.0
    await _write(app, bob.root_doc_id, root)
    for page in (inner, deeper, kept):
        await _write(app, str(page), _page_doc(_paragraph(_page_link(hub, "Accueil"))))
    await _write(
        app,
        str(hub),
        _page_doc(_paragraph(_page_link(inner, "Dedans"), _page_link(deeper, "Plus bas"))),
    )
    await _settle(app, bob.workspace_id)

    links = await _links(client, bob, hub)
    assert _ids(links["incoming"]) == [("Gardée", "content")]
    assert links["outgoing"] == []


async def test_links_of_a_page_deleted_for_good_go_with_it(
    app: FastAPI, client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    """#459: the excerpts read from a page erased from the trash are not kept."""
    services = app.state.services
    services.link_projector.delay = 0.05
    bob = await make_account()
    hub, gone = uuid4(), uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(hub, "page", "Accueil"), NewItem(gone, "page", "Partie")], None)
    await _write(app, bob.root_doc_id, root)
    await _write(app, str(gone), _page_doc(_paragraph(_text("secret "), _page_link(hub, "x"))))
    await _write(app, str(hub), _page_doc(_paragraph(_page_link(gone, "Partie"))))
    await _settle(app, bob.workspace_id)

    async def rows() -> tuple[int, int, int]:
        async with services.engine.connect() as conn:
            source = (
                await conn.execute(
                    text("SELECT count(*) FROM page_links WHERE source_page_id = :p"), {"p": gone}
                )
            ).scalar_one()
            target = (
                await conn.execute(
                    text("SELECT count(*) FROM page_links WHERE target_page_id = :p"), {"p": gone}
                )
            ).scalar_one()
            origin = (
                await conn.execute(
                    text("SELECT count(*) FROM page_link_origins WHERE origin_id = :p"), {"p": gone}
                )
            ).scalar_one()
        return source, target, origin

    assert await rows() == (1, 1, 1)
    before = root.get_state()
    del root.get("pages", type=Map)[str(gone)]
    await services.hub.apply_server_update(bob.root_doc_id, root.get_update(before))
    await _settle(app, bob.workspace_id)
    # The link from the page that stays is kept (it shows nothing while the page is gone).
    assert await rows() == (0, 1, 0)


def _synced(sync_id: UUID) -> dict[str, Any]:
    return {"type": "syncedBlock", "attrs": {"syncId": str(sync_id)}}


async def test_links_in_synced_blocks_count_for_the_pages_showing_them(
    app: FastAPI, client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    """#446: a link in a synced block counts for each page that shows the block."""
    services = app.state.services
    bob = await make_account()
    target, own, shows, nested, away, sync, outer = (uuid4() for _ in range(7))
    missing = uuid4()
    root: Doc[Any] = Doc()
    names = {target: "Target", own: "Own", shows: "Shows", nested: "Nested", away: "Away"}
    add_items(root, [NewItem(page, "page", name) for page, name in names.items()], None)
    contents = root.get("synced", type=Map)
    for content in (sync, outer):
        contents[str(content)] = Map({"createdAt": 1.0})
    await _write(app, bob.root_doc_id, root)
    await services.projector.flush()
    link = _page_link(target, "Target")
    await _write(
        app,
        str(sync),
        _page_doc(_paragraph(_text("See "), link), _paragraph(_page_link(missing, "Gone"))),
    )
    await _write(app, str(outer), _page_doc(_synced(sync)))
    await _write(app, str(own), _page_doc(_synced(sync), _paragraph(_text("Mine: "), link)))
    await _write(app, str(shows), _page_doc(_synced(sync)))
    await _write(app, str(nested), _page_doc(_synced(outer)))
    # Shown by the page it links to: a link to itself.
    await _write(app, str(target), _page_doc(_synced(sync)))

    async def settle() -> None:
        await services.indexer.flush()
        await _settle(app, bob.workspace_id)

    await settle()
    links = await _links(client, bob, target)
    assert [(p["title"], p["excerpt"], p["synced"]) for p in links["incoming"]] == [
        ("Nested", "See Target", True),
        # The link written in the page itself comes first.
        ("Own", "Mine: Target", False),
        ("Shows", "See Target", True),
    ]
    assert links["outgoing"] == []
    outgoing = (await _links(client, bob, shows))["outgoing"]
    assert [(p["title"], p["synced"]) for p in outgoing] == [("Target", True)]

    workspace = UUID(bob.workspace_id)
    graph = await services.links.graph(workspace)
    assert {(e.source_id, e.target_id) for e in graph.edges} == {
        (page, target) for page in (own, shows, nested)
    }
    cleanup = await services.links.cleanup(workspace)
    assert {(d.source_id, d.target_id) for d in cleanup.dead_links} == {
        (page, missing) for page in (own, shows, nested, target)
    }
    assert [p.page_id for p in cleanup.orphans if p.page_id in (target, away)] == [away]

    # The block leaves a page, and comes to another.
    for page, block in ((shows, _paragraph(_text("Nothing"))), (away, _synced(sync))):
        doc: Doc[Any] = Doc()
        doc.apply_update((await services.load_doc(str(page))).get_update())
        before = doc.get_state()
        fragment = doc.get(CONTENT, type=XmlFragment)
        with doc.transaction():
            while len(fragment.children):
                del fragment.children[0]
        write_fragment(fragment, _doc(block))
        await services.hub.apply_server_update(str(page), doc.get_update(before))
    await settle()
    incoming = (await _links(client, bob, target))["incoming"]
    assert [p["title"] for p in incoming] == ["Away", "Nested", "Own"]


async def test_catch_up_reads_the_synced_contents(
    app: FastAPI, client: httpx.AsyncClient, make_account: MakeAccount
) -> None:
    """Those written before the links of synced blocks counted (#446)."""
    services = app.state.services
    bob = await make_account()
    target, shows, sync = uuid4(), uuid4(), uuid4()
    root: Doc[Any] = Doc()
    add_items(root, [NewItem(target, "page", "Target"), NewItem(shows, "page", "Shows")], None)
    root.get("synced", type=Map)[str(sync)] = Map({"createdAt": 1.0})
    await _write(app, bob.root_doc_id, root)
    await _write(app, str(sync), _page_doc(_paragraph(_page_link(target, "Target"))))
    await _write(app, str(shows), _page_doc(_synced(sync)))
    await services.indexer.flush()
    await _settle(app, bob.workspace_id)
    async with services.engine.begin() as conn:
        for table, column in (("page_links", "origin_id"), ("page_link_origins", "origin_id")):
            await conn.execute(
                text(f"DELETE FROM {table} WHERE {column} = :id"),  # noqa: S608
                {"id": sync},
            )
    assert (await _links(client, bob, target))["incoming"] == []
    await services.link_projector.catch_up(UUID(bob.workspace_id))
    assert _ids((await _links(client, bob, target))["incoming"]) == [("Shows", "content")]
