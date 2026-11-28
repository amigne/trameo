"""Espaces de travail, adhésions, invitations."""

from trameo.workspaces.service import (
    WorkspaceInfo,
    WorkspaceService,
    parse_root_doc_id,
    root_doc_id,
)

__all__ = ["WorkspaceInfo", "WorkspaceService", "parse_root_doc_id", "root_doc_id"]
