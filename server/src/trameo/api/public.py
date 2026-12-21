"""The public API (#213): the operations of `/api/v1` promised stable to scripts and other
tools, and the OpenAPI document that describes them alone (`trameo openapi --public`).

Within `/api/v1`, a public operation keeps its path, its parameters and the fields of its
answers; new optional parameters and new fields may appear. An operation that must change
is deprecated first (marked `deprecated` in the document) and kept for at least two minor
versions; a breaking change goes to `/api/v2`."""

from __future__ import annotations

from typing import Any

PUBLIC_OPERATIONS = frozenset(
    {
        # Who the token belongs to.
        "getSession",
        # Workspaces and their tree.
        "listWorkspaces",
        "listPages",
        "listTags",
        "getPage",
        # Pages as Markdown.
        "exportPageMarkdown",
        "createPage",
        "writePageContent",
        "setPageProperties",
        # Filing pages as the workspace expects (#499).
        "movePage",
        "changePageTags",
        "listTemplates",
        "getAiGuidelines",
        # Databases (ADR 0023).
        "getDatabase",
        "addDatabaseRow",
        "updateDatabaseRow",
        "trashDatabaseRow",
        "exportDatabaseCsv",
        # Files.
        "uploadFile",
        "getFile",
        # Search.
        "searchPages",
        "searchPagesByMeaning",
    }
)

_METHODS = {"get", "put", "post", "patch", "delete"}

_DESCRIPTION = """The public API of Trameo: workspaces, their tree, pages read and written as
Markdown, page properties, database rows, tags, files and search.

**Authentication**: a personal access token, created in the account settings, sent as
`Authorization: Bearer <token>`. A read-only token can only read. The token acts with the
rights of its owner, within its workspaces.

**Errors**: a JSON body `{"detail": "...", "code": "..."}`; `code` is stable, `detail` is a
message for people. 401: missing or invalid token; 403: not allowed (role, read-only token);
404: unknown or not visible; 422: invalid input; 429: too many requests, retry after the
`Retry-After` header.

**Lists** return all their items, except searches, limited by `limit`.

**Writes** are changes to the page made by the token's owner, as in the editor: they show
in the page history and can be undone there.

**Versions**: within `/api/v1`, these operations keep their paths, parameters and fields;
new optional parameters and fields may appear. An operation that must change is first
marked deprecated and kept for at least two minor versions."""


def _refs(node: Any, found: set[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            found.add(ref.rsplit("/", 1)[1])
        for value in node.values():
            _refs(value, found)
    elif isinstance(node, list):
        for value in node:
            _refs(value, found)


def public_openapi(full: dict[str, Any]) -> dict[str, Any]:
    """The document of the public operations only, with the schemas they use."""
    paths: dict[str, Any] = {}
    for path, item in full.get("paths", {}).items():
        kept = {
            method: operation
            for method, operation in item.items()
            if method in _METHODS and operation.get("operationId") in PUBLIC_OPERATIONS
        }
        if kept:
            paths[path] = kept
    schemas: dict[str, Any] = full.get("components", {}).get("schemas", {})
    needed: set[str] = set()
    _refs(paths, needed)
    pending = list(needed)
    while pending:
        found: set[str] = set()
        _refs(schemas.get(pending.pop(), {}), found)
        for name in found - needed:
            needed.add(name)
            pending.append(name)
    info = {**full.get("info", {}), "title": "Trameo public API", "description": _DESCRIPTION}
    return {
        "openapi": full["openapi"],
        "info": info,
        "servers": [{"url": "/", "description": "Your Trameo server"}],
        "security": [{"token": []}],
        "paths": paths,
        "components": {
            "schemas": {name: schemas[name] for name in sorted(needed)},
            "securitySchemes": {
                "token": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "A personal access token.",
                }
            },
        },
    }
