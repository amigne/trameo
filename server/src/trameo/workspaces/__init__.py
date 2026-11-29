"""Espaces de travail : espaces personnels et partagés."""

from trameo.workspaces.service import (
    InvalidWorkspaceName,
    WorkspaceInfo,
    WorkspaceService,
    parse_root_doc_id,
    root_doc_id,
)

__all__ = [
    "InvalidWorkspaceName",
    "WorkspaceInfo",
    "WorkspaceService",
    "parse_root_doc_id",
    "root_doc_id",
]
