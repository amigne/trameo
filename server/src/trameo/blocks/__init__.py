"""Blocs des pages : lecture du contenu Yjs, conversion en Markdown et en texte brut.

Module sans état ni base de données, utilisable par les autres modules (export, recherche,
miroir). C'est aussi l'interface publique des modules de blocs tiers côté serveur.
"""

from trameo.blocks.content import Node, fragment_to_json, normalize, write_fragment
from trameo.blocks.markdown import escape_line_start, escape_markdown, stable_json
from trameo.blocks.registry import (
    ENTRY_POINT_GROUP,
    Attrs,
    BlockConverter,
    BlockModule,
    BlockRegistry,
    DuplicateBlockError,
    MarkConverter,
    MarkdownContext,
    installed_modules,
)

__all__ = [
    "ENTRY_POINT_GROUP",
    "Attrs",
    "BlockConverter",
    "BlockModule",
    "BlockRegistry",
    "DuplicateBlockError",
    "MarkConverter",
    "MarkdownContext",
    "Node",
    "escape_line_start",
    "escape_markdown",
    "fragment_to_json",
    "installed_modules",
    "normalize",
    "stable_json",
    "write_fragment",
]
