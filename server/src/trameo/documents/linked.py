"""Columns of a database computed from the documents of other databases: reverse
relations (#416, ADR 0054) then rollups (#417, ADR 0055), which can read a reverse
relation. Each database document they need is loaded once.
"""

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from pycrdt import Doc

from trameo.documents.properties import LinkedColumns, page_titles
from trameo.documents.reverse import LoadDoc, live_databases, reverse_columns, reverse_sources
from trameo.documents.rollup import rollup_columns, rollup_targets


async def load_linked(
    root: Doc[Any],
    database_id: UUID,
    db: Doc[Any],
    load: LoadDoc,
    people: Mapping[str, str] | None = None,
) -> LinkedColumns:
    """The reverse relations and rollups of the database `database_id` (document `db`),
    the documents of the databases they read loaded with `load` (document id → document;
    `db` itself is reused). Only databases of the tree of `root` outside the trash are
    read: a rollup of another one is not shown. `people` (account id → name): what the
    formulas of the linked databases and the `list` function read for people."""
    docs: dict[UUID, Doc[Any]] = {}

    async def doc_of(target: UUID) -> Doc[Any]:
        if target not in docs:
            docs[target] = db if target == database_id else await load(str(target))
        return docs[target]

    for source in reverse_sources(root, db):
        await doc_of(source)
    reverse = reverse_columns(root, database_id, db, docs)
    live = live_databases(root)
    for target in rollup_targets(db, reverse.names):
        if target in live:
            await doc_of(target)
    return await rollup_columns(root, database_id, db, reverse, docs, people, page_titles(root))
