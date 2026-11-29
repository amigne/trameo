"""Arborescence des pages, telle que stockée dans le document Yjs racine d'un espace.

Le schéma est partagé avec `packages/workspace/src/schema.ts` : les deux côtés doivent
rester identiques. Le client fait autorité sur le contenu (CRDT). Le serveur ne fait que
lire l'arbre (projection) et créer l'état initial d'un espace.

    pages: Map<page_id, Map>
      parent     str | None    page parente, None à la racine
      order      str           clé d'ordre fractionnaire parmi les sœurs
      title      Text          titre (fusion caractère par caractère)
      icon       str | None    émoji
      trashedAt  float | None  date de mise à la corbeille, en ms depuis l'époque Unix
      createdAt  float         date de création, en ms
    meta: Map
      schema     float         version du schéma
"""

import time
import uuid
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pycrdt import Doc, Map, Text, XmlFragment

from trameo.blocks import write_fragment

SCHEMA_VERSION = 1
PAGES = "pages"
META = "meta"
# Champ du document de page lu par l'éditeur (TipTap, extension Collaboration).
CONTENT = "content"
FIRST_ORDER = "a0"
# Bornes de la projection (les valeurs viennent des clients).
MAX_ORDER = 128
MAX_ICON = 32


@dataclass(frozen=True, slots=True)
class PageNode:
    id: UUID
    parent_id: UUID | None
    order: str
    title: str
    icon: str | None
    trashed_at_ms: float | None


def _uuid(value: object) -> UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def read_tree(doc: Doc[Any]) -> list[PageNode]:
    """Lit l'arbre en ignorant les entrées mal formées (le document vient des clients)."""
    pages = doc.get(PAGES, type=Map)
    nodes: list[PageNode] = []
    for key, entry in pages.items():
        page_id = _uuid(key)
        if page_id is None or not isinstance(entry, Map):
            continue
        title = entry.get("title")
        order = entry.get("order")
        icon = entry.get("icon")
        trashed = entry.get("trashedAt")
        nodes.append(
            PageNode(
                id=page_id,
                parent_id=_uuid(entry.get("parent")),
                order=order[:MAX_ORDER] if isinstance(order, str) else "",
                title=str(title) if isinstance(title, Text) else "",
                icon=icon[:MAX_ICON] if isinstance(icon, str) else None,
                trashed_at_ms=float(trashed) if isinstance(trashed, int | float) else None,
            )
        )
    return nodes


def page_in_tree(doc: Doc[Any], page_id: UUID) -> bool:
    """Vrai si l'arbre (document racine d'un espace) contient cette page."""
    return str(page_id) in doc.get(PAGES, type=Map)


def effective_parents(nodes: list[PageNode]) -> dict[UUID, UUID | None]:
    """Parent retenu pour chaque page, sans cycle ni parent absent.

    Deux déplacements simultanés peuvent former un cycle (A sous B pendant que B passe
    sous A). On le casse de façon déterministe : la page du cycle au plus petit
    identifiant remonte à la racine. Même règle que `packages/workspace/src/tree.ts`.
    """
    parents: dict[UUID, UUID | None] = {}
    known = {node.id for node in nodes}
    for node in nodes:
        parents[node.id] = node.parent_id if node.parent_id in known else None
    state: dict[UUID, int] = {}  # 1 = en cours de visite, 2 = terminé
    for start in sorted(parents, key=str):
        path: list[UUID] = []
        current: UUID | None = start
        while current is not None and state.get(current) is None:
            state[current] = 1
            path.append(current)
            current = parents[current]
        if current is not None and state.get(current) == 1:
            cycle = path[path.index(current) :]
            parents[min(cycle, key=str)] = None
        for visited in path:
            state[visited] = 2
    return parents


def initial_workspace(now_ms: float | None = None) -> tuple[UUID, bytes, bytes]:
    """État initial d'un espace : une page d'accueil.

    Renvoie (identifiant de la page, mise à jour du document racine, mise à jour du
    document de la page).
    """
    page_id = uuid.uuid4()
    created = now_ms if now_ms is not None else time.time() * 1000

    root: Doc[Any] = Doc()
    root.get(META, type=Map)["schema"] = float(SCHEMA_VERSION)
    root.get(PAGES, type=Map)[str(page_id)] = Map(
        {
            "parent": None,
            "order": FIRST_ORDER,
            "title": Text("Bienvenue"),
            "icon": "👋",
            "trashedAt": None,
            "createdAt": float(created),
        }
    )

    page: Doc[Any] = Doc()
    write_fragment(page.get(CONTENT, type=XmlFragment), WELCOME)
    return page_id, root.get_update(), page.get_update()


def _p(*runs: str | dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "paragraph",
        "content": [{"type": "text", "text": r} if isinstance(r, str) else r for r in runs],
    }


def _bold(text: str) -> dict[str, Any]:
    return {"type": "text", "text": text, "marks": [{"type": "bold"}]}


def _task(text: str, *, checked: bool = False) -> dict[str, Any]:
    return {"type": "taskItem", "attrs": {"checked": checked}, "content": [_p(text)]}


# Contenu de la page d'accueil, au format JSON ProseMirror (blocs de base uniquement).
WELCOME: dict[str, Any] = {
    "type": "doc",
    "content": [
        _p(
            "Trameo enregistre vos notes sur cet appareil et les synchronise avec le serveur. "
            "Vous pouvez écrire hors ligne : tout se fusionne au retour du réseau."
        ),
        {
            "type": "callout",
            "attrs": {"tone": "tip"},
            "content": [
                _p(
                    "Tapez ",
                    _bold("/"),
                    " pour insérer un bloc : titre, liste, tâches, code, encadré… "
                    "Sélectionnez du texte pour le mettre en forme.",
                )
            ],
        },
        {
            "type": "heading",
            "attrs": {"level": 2},
            "content": [{"type": "text", "text": "Pour commencer"}],
        },
        {
            "type": "taskList",
            "content": [
                _task("Ouvrir cette page", checked=True),
                _task("Créer une page avec le bouton + de la barre latérale"),
                _task("Glisser un bloc par sa poignée ⋮⋮ pour le déplacer"),
            ],
        },
        {
            "type": "bulletList",
            "content": [
                {"type": "listItem", "content": [_p(line)]}
                for line in (
                    "Glissez-déposez les pages pour les ranger ou les imbriquer.",
                    "Une page supprimée part dans la corbeille, d'où vous pouvez la restaurer.",
                )
            ],
        },
    ],
}
