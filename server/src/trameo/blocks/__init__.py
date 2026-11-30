"""Blocs des pages : lecture du contenu Yjs, conversion en Markdown et en texte brut.

Module sans état ni base de données, utilisable par les autres modules (export, recherche,
miroir). C'est aussi l'interface publique des modules de blocs tiers côté serveur.
"""

from trameo.blocks.content import Node, fragment_to_json, normalize, write_fragment
from trameo.blocks.files import (
    EXPORT_DIR,
    FILE_ATTR,
    collect_file_ids,
    export_path,
    file_id,
    file_names,
)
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
    "EXPORT_DIR",
    "FILE_ATTR",
    "Attrs",
    "BlockConverter",
    "BlockModule",
    "BlockRegistry",
    "DuplicateBlockError",
    "MarkConverter",
    "MarkdownContext",
    "Node",
    "collect_file_ids",
    "escape_line_start",
    "escape_markdown",
    "export_path",
    "file_id",
    "file_names",
    "fragment_to_json",
    "installed_modules",
    "normalize",
    "stable_json",
    "write_fragment",
]
