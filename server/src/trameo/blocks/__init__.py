"""Page blocks: reading the Yjs content, converting it to Markdown and plain text.

A module without state or database, usable by the other modules (export, search,
mirror). It is also the public interface of third-party block modules on the server.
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
from trameo.blocks.html import HtmlContext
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
from trameo.blocks.synced import (
    SYNC_ATTR,
    SYNCED_BLOCK,
    LoadSynced,
    collect_synced_ids,
    expand_synced,
    sync_id,
)

__all__ = [
    "ENTRY_POINT_GROUP",
    "EXPORT_DIR",
    "FILE_ATTR",
    "SYNCED_BLOCK",
    "SYNC_ATTR",
    "Attrs",
    "BlockConverter",
    "BlockModule",
    "BlockRegistry",
    "DuplicateBlockError",
    "HtmlContext",
    "LoadSynced",
    "MarkConverter",
    "MarkdownContext",
    "Node",
    "collect_file_ids",
    "collect_synced_ids",
    "escape_line_start",
    "escape_markdown",
    "expand_synced",
    "export_path",
    "file_id",
    "file_names",
    "fragment_to_json",
    "installed_modules",
    "normalize",
    "stable_json",
    "sync_id",
    "write_fragment",
]
