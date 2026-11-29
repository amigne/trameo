"""Assemblage des services au démarrage (racine de composition).

Les modules métier ne se connaissent pas entre eux : c'est ici qu'on les relie.
"""

from dataclasses import dataclass
from typing import Any

from pycrdt import Doc
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.access.policy import can_access_document
from trameo.blocks import BlockRegistry, installed_modules
from trameo.documents import DocumentService, TreeProjector, initial_workspace, read_tree
from trameo.sync import DocStore, SyncHub
from trameo.workspaces import WorkspaceService, parse_root_doc_id

# Verrou consultatif qui sérialise l'initialisation des espaces entre processus.
_SEED_LOCK = 0x7472_616D_656F_0003


@dataclass(slots=True)
class Services:
    engine: AsyncEngine
    store: DocStore
    workspaces: WorkspaceService
    documents: DocumentService
    projector: TreeProjector
    hub: SyncHub
    blocks: BlockRegistry


def build_services(engine: AsyncEngine) -> Services:
    store = DocStore(engine)
    documents = DocumentService(engine)
    projector = TreeProjector(documents)

    def on_change(doc_id: str, doc: Doc[Any]) -> None:
        workspace_id = parse_root_doc_id(doc_id)
        if workspace_id is not None:
            projector.notify(workspace_id, doc)

    return Services(
        engine=engine,
        store=store,
        workspaces=WorkspaceService(engine),
        documents=documents,
        projector=projector,
        hub=SyncHub(store, can_access_document, on_change),
        blocks=BlockRegistry(installed_modules()),
    )


async def prepare_default_workspace(services: Services) -> None:
    """Crée l'espace par défaut et sa page d'accueil au premier démarrage, puis le projette.

    Idempotent : on n'écrit l'état initial que si le document racine est vide.
    """
    workspace = await services.workspaces.ensure_default()
    async with services.engine.connect() as lock:
        await lock.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _SEED_LOCK})
        await lock.commit()
        try:
            if await services.store.count_updates(workspace.root_doc_id) == 0:
                page_id, tree_update, page_update = initial_workspace()
                await services.store.append(str(page_id), page_update)
                await services.store.append(workspace.root_doc_id, tree_update)
            loaded = await services.store.load(workspace.root_doc_id)
            await services.documents.replace_tree(workspace.id, read_tree(loaded.doc))
        finally:
            await lock.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _SEED_LOCK})
            await lock.commit()
