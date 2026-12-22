"""Extraction and queries of the links between pages (#98, ADR 0056)."""

from trameo.links.projector import LinkProjector, LinkReaders
from trameo.links.service import (
    Cleanup,
    CleanupPage,
    DeadLink,
    GraphEdge,
    GraphNode,
    LinkedPage,
    LinkService,
    PageLinks,
    Unprojected,
    WorkspaceGraph,
    dead_link_key,
    duplicate_key,
    orphan_key,
)

__all__ = [
    "Cleanup",
    "CleanupPage",
    "DeadLink",
    "GraphEdge",
    "GraphNode",
    "LinkProjector",
    "LinkReaders",
    "LinkService",
    "LinkedPage",
    "PageLinks",
    "Unprojected",
    "WorkspaceGraph",
    "dead_link_key",
    "duplicate_key",
    "orphan_key",
]
