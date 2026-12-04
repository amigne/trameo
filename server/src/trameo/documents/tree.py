"""Arborescence et tags, tels que stockés dans le document Yjs racine d'un espace.

Le schéma est partagé avec `packages/workspace/src/schema.ts` : les deux côtés doivent
rester identiques. Le client fait autorité sur le contenu (CRDT). Le serveur ne fait que
lire l'arbre (projection) et créer l'état initial d'un espace.

    pages: Map<item_id, Map>   éléments de l'arbre (pages, dossiers…)
      kind       str           `page`, `folder` ou un type à venir ; absent = `page`
      parent     str | None    élément parent, None à la racine
      order      str           clé d'ordre fractionnaire parmi les sœurs
      title      Text          titre (fusion caractère par caractère)
      icon       str | None    émoji, ou « icon:<nom>[:<couleur>] » (ADR 0011)
      cover      dict          cover image (#15, `covers.py`)
      description str          short text under the title (databases, #17)
      locked     True          read-only until unlocked (#4); absent = unlocked
      aliases    list[str]     other names of the page (#4): search and `[[` links
      listView   dict          a folder's columns, sort and filters (#4, `listview.ts`)
      journal    str           `YYYY-MM-DD`: the page is that day's journal (#4)
      journalHome True         the folder where new journal pages go
      template   True          a template (ADR 0017); under a database, a row template
      templateParent str       the template it inherits from (ADR 0026)
      defaultTemplate str      folder or database: template of its new pages or rows
      width      str           largeur d'affichage : `wide` ou `full` ; absente = `narrow`
      trashedAt  float | None  date de mise à la corbeille, en ms depuis l'époque Unix
      createdAt  float         date de création, en ms
      tag:<id>   True          la page porte ce tag (une clé par tag)
      prop:<id>  Any           property value (ADR 0014, `properties.py`)
    tags: Map<tag_id, Map>
      name       str           nom affiché
      color      str           nom de couleur (`TAG_COLORS`)
      createdAt  float         date de création, en ms
    properties: Map<property_id, Map>   workspace properties (ADR 0014)
    collections: Map<collection_id, Map>   collections (ADR 0020): name, order, rules,
                                           match, sort, pages (manual list)
    meta: Map
      schema     float         version du schéma
"""

import re
import time
import unicodedata
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any
from uuid import UUID

from pycrdt import Doc, Map, Text, XmlFragment

from trameo.blocks import write_fragment
from trameo.core.attributes import clean_aliases, is_day
from trameo.core.planned import Cover, PlannedCollection, PlannedValue
from trameo.documents.covers import COVER
from trameo.documents.properties import PropertyWriter

SCHEMA_VERSION = 2
PAGES = "pages"
TAGS = "tags"
META = "meta"
TAG_PREFIX = "tag:"
TAG_COLORS = ("gray", "red", "orange", "yellow", "green", "blue", "purple", "pink")
# Champ du document de page lu par l'éditeur (TipTap, extension Collaboration).
CONTENT = "content"
FIRST_ORDER = "a0"
# Bornes de la projection (les valeurs viennent des clients).
MAX_ORDER = 128
MAX_ICON = 32
MAX_KIND = 32
MAX_TAG_NAME = 60
MAX_DESCRIPTION = 2000


@dataclass(frozen=True, slots=True)
class PageNode:
    id: UUID
    parent_id: UUID | None
    order: str
    title: str
    icon: str | None
    trashed_at_ms: float | None
    kind: str = "page"
    # Identifiants bruts, tels qu'écrits (voir `TagIndex.resolve`).
    tag_ids: tuple[UUID, ...] = ()
    # A template (ADR 0017), or a row template under a database (#19).
    template: bool = False


@dataclass(frozen=True, slots=True)
class TagNode:
    id: UUID
    name: str
    color: str


@dataclass(frozen=True, slots=True)
class TagIndex:
    """Tags d'un espace, homonymes fusionnés.

    Deux appareils hors ligne peuvent créer chacun un tag du même nom : le tag au plus
    petit identifiant fait foi. Même règle que `packages/workspace/src/tags.ts`.
    """

    tags: list[TagNode]
    canonical: dict[UUID, UUID] = field(default_factory=dict)

    def resolve(self, ids: tuple[UUID, ...]) -> list[UUID]:
        """Tags d'une page, sans doublon ni tag supprimé."""
        found: list[UUID] = []
        for tag_id in ids:
            kept = self.canonical.get(tag_id)
            if kept is not None and kept not in found:
                found.append(kept)
        return found


def _uuid(value: object) -> UUID | None:
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


def clean_tag_name(name: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", name)).strip()[:MAX_TAG_NAME]


def tag_key(name: str) -> str:
    return clean_tag_name(name).lower()


def _tag_ids(entry: Map[Any]) -> tuple[UUID, ...]:
    ids: list[UUID] = []
    for key, value in entry.items():
        if value is True and key.startswith(TAG_PREFIX):
            tag_id = _uuid(key[len(TAG_PREFIX) :])
            if tag_id is not None:
                ids.append(tag_id)
    return tuple(sorted(ids, key=str))


def read_tags(doc: Doc[Any]) -> TagIndex:
    """Lit les tags en ignorant les entrées mal formées et en fusionnant les homonymes."""
    raw: list[TagNode] = []
    for key, entry in doc.get(TAGS, type=Map).items():
        tag_id = _uuid(key)
        if tag_id is None or not isinstance(entry, Map):
            continue
        name = entry.get("name")
        color = entry.get("color")
        cleaned = clean_tag_name(name) if isinstance(name, str) else ""
        if not cleaned:
            continue
        raw.append(TagNode(tag_id, cleaned, color if color in TAG_COLORS else "gray"))
    kept: dict[str, TagNode] = {}
    canonical: dict[UUID, UUID] = {}
    for tag in sorted(raw, key=lambda t: str(t.id)):
        first = kept.setdefault(tag_key(tag.name), tag)
        canonical[tag.id] = first.id
    return TagIndex(list(kept.values()), canonical)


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
        kind = entry.get("kind")
        nodes.append(
            PageNode(
                id=page_id,
                parent_id=_uuid(entry.get("parent")),
                order=order[:MAX_ORDER] if isinstance(order, str) else "",
                title=str(title) if isinstance(title, Text) else "",
                icon=icon[:MAX_ICON] if isinstance(icon, str) else None,
                trashed_at_ms=float(trashed) if isinstance(trashed, int | float) else None,
                kind=kind[:MAX_KIND] if isinstance(kind, str) and kind else "page",
                tag_ids=_tag_ids(entry),
                template=entry.get("template") is True,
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
            "kind": "page",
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


# --- Ajout d'éléments par le serveur (import) ------------------------------------------

_DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def _integer_length(head: str) -> int:
    if "a" <= head <= "z":
        return ord(head) - ord("a") + 2
    if "A" <= head <= "Z":
        return ord("Z") - ord(head) + 2
    raise ValueError(f"clé d'ordre invalide : {head!r}")


def _increment_integer(integer: str) -> str | None:
    head, digits = integer[0], list(integer[1:])
    for i in range(len(digits) - 1, -1, -1):
        value = _DIGITS.index(digits[i]) + 1
        if value == len(_DIGITS):
            digits[i] = _DIGITS[0]
            continue
        digits[i] = _DIGITS[value]
        return head + "".join(digits)
    if head == "Z":
        return "a" + _DIGITS[0]
    if head == "z":
        return None
    following = chr(ord(head) + 1)
    if following > "a":
        digits.append(_DIGITS[0])
    else:
        digits.pop()
    return following + "".join(digits)


def order_after(key: str | None) -> str:
    """Clé d'ordre placée après `key`, comme `generateKeyBetween(key, null)` de la
    bibliothèque `fractional-indexing` du client."""
    if not key:
        return FIRST_ORDER
    try:
        integer = key[: _integer_length(key[0])]
        if any(c not in _DIGITS for c in integer[1:]) or len(integer) != _integer_length(key[0]):
            raise ValueError(key)
        following = _increment_integer(integer)
    except ValueError:
        return FIRST_ORDER
    # Au-delà de « z… », la bibliothèque ajouterait une partie fractionnaire : on repart
    # de la clé donnée, ce qui suffit à trier après elle.
    return following if following is not None else key + "V"


@dataclass(frozen=True, slots=True)
class NewItem:
    """Élément à ajouter à l'arbre. `parent_id` None : sous le parent de l'ajout."""

    id: UUID
    kind: str
    title: str
    parent_id: UUID | None = None
    icon: str | None = None
    created_ms: float | None = None
    edited_ms: float | None = None
    tags: tuple[str, ...] = ()
    properties: tuple[PlannedValue, ...] = ()
    cover: Cover | None = None
    description: str = ""
    # Display width: "wide" or "full"; None keeps the default (narrow).
    width: str | None = None
    # A page template (ADR 0017), kept out of the tree by the clients.
    template: bool = False
    # Other names of the page (#4).
    aliases: tuple[str, ...] = ()
    # The day this page is the journal of (#4), `YYYY-MM-DD`.
    journal: str | None = None


def add_items(
    doc: Doc[Any],
    items: list[NewItem],
    under: UUID | None,
    tag_colors: dict[str, str] | None = None,
    collections: list[PlannedCollection] | None = None,
    created_by: UUID | None = None,
) -> bytes:
    """Ajoute des éléments à l'arbre d'un espace, dans l'ordre de la liste, et renvoie la
    mise à jour correspondante (à diffuser par le hub).

    Les éléments sans parent vont sous `under` (None : à la racine), après les éléments
    existants. Les tags sont repris par nom, et créés s'ils n'existent pas, avec leur
    couleur dans `tag_colors` (gris sinon) ; un tag existant garde la sienne.
    """
    colors = {tag_key(name): color for name, color in (tag_colors or {}).items()}
    before = doc.get_state()
    pages = doc.get(PAGES, type=Map)
    tags = doc.get(TAGS, type=Map)
    now = time.time() * 1000
    last: dict[UUID | None, str | None] = {}
    for node in read_tree(doc):
        if node.parent_id == under and node.order > (last.get(under) or ""):
            last[under] = node.order
    known = {tag_key(t.name): t.id for t in read_tags(doc).tags}
    with doc.transaction(origin="import"):
        properties = PropertyWriter(doc)

        def tag_named(name: str) -> UUID | None:
            cleaned = clean_tag_name(name)
            if not cleaned:
                return None
            tag_id = known.get(tag_key(cleaned))
            if tag_id is None:
                tag_id = uuid.uuid4()
                known[tag_key(cleaned)] = tag_id
                color = colors.get(tag_key(cleaned))
                tags[str(tag_id)] = Map(
                    {
                        "name": cleaned,
                        "color": color if color in TAG_COLORS else "gray",
                        "createdAt": float(now),
                    }
                )
            return tag_id

        for item in items:
            parent = item.parent_id if item.parent_id is not None else under
            order = order_after(last.get(parent))
            last[parent] = order
            entry: dict[str, Any] = {
                "kind": item.kind,
                "parent": str(parent) if parent is not None else None,
                "order": order,
                "title": Text(item.title),
                "icon": item.icon,
                "trashedAt": None,
                "createdAt": float(item.created_ms if item.created_ms is not None else now),
            }
            # The account that added the items (ADR 0022): an import, by whoever started it.
            if created_by is not None:
                entry["createdBy"] = str(created_by)
            if item.edited_ms is not None:
                entry["editedAt"] = float(item.edited_ms)
            for name in item.tags:
                tag_id = tag_named(name)
                if tag_id is not None:
                    entry[f"{TAG_PREFIX}{tag_id}"] = True
            entry.update(properties.values(list(item.properties)))
            if item.cover is not None:
                entry[COVER] = item.cover.as_json()
            if item.description.strip():
                entry["description"] = item.description[:MAX_DESCRIPTION]
            aliases = clean_aliases(list(item.aliases))
            if aliases:
                entry["aliases"] = aliases
            if item.journal is not None and is_day(item.journal):
                entry["journal"] = item.journal
            if item.width in ("wide", "full"):
                entry["width"] = item.width
            if item.template:
                entry["template"] = True
            pages[str(item.id)] = Map(entry)
        _write_collections(doc, collections or [], properties, tag_named)
    return doc.get_update(before)


COLLECTIONS = "collections"
_BUILT_IN_COLUMNS = ("title", "createdAt")


def _write_collections(
    doc: Doc[Any],
    collections: list[PlannedCollection],
    properties: PropertyWriter,
    tag_named: Callable[[str], UUID | None],
) -> None:
    """Collections of an import (ADR 0020, `packages/workspace/src/collections.ts`), after
    the existing ones. Tags and properties are matched by name, created when missing."""
    target = doc.get(COLLECTIONS, type=Map)
    last: str | None = None
    for entry in target.values():
        order = entry.get("order") if isinstance(entry, Map) else None
        if isinstance(order, str) and (last is None or order > last):
            last = order
    for collection in collections:
        rules: list[dict[str, Any]] = []
        for rule in collection.rules[:20]:
            out: dict[str, Any] = {"op": rule.op}
            if rule.column in _BUILT_IN_COLUMNS:
                out["property"] = rule.column
            elif rule.column == "tags":
                out["property"] = "tags"
                if rule.value is not None:
                    tag_id = tag_named(str(rule.value))
                    if tag_id is None:
                        continue
                    rule = replace(rule, value=str(tag_id))
            else:
                property_id = properties.property(rule.column, rule.property_type or "text")
                if property_id is None:
                    continue
                out["property"] = property_id
            if rule.value is not None:
                out["value"] = rule.value
            rules.append(out)
        last = order_after(last)
        fields: dict[str, Any] = {
            "name": collection.name.strip()[:80] or "Sans nom",
            "order": last,
            "rules": rules,
            "pages": Map({str(page): True for page in collection.pages}),
        }
        if collection.match == "any":
            fields["match"] = "any"
        target[str(uuid.uuid4())] = Map(fields)
