"""Block migrations between module versions (#227, ADR 0049).

A block whose module declares migrations carries the version of its shape in the
`blockVersion` attribute; a block without it is version 1. A module declares, per block
type, its current version and steps: `migrations[n]` turns the attributes of a version n
block into those of version n+1. A version without a step changed nothing stored (a new
optional attribute, for example). Steps only change attributes: type and content stay, so
that two devices migrating the same block at once write the same values.

The same steps exist on the client (`packages/editor/src/migrations.ts`), checked on the
shared cases of `fixtures/blocks`. The client writes the migration into the page when it
opens it; the server never writes, it migrates the JSON before exports, search and the
mirror. A block newer than the installed module is left as it is, and converted as a
block this server does not know.
"""

from collections.abc import Callable, Mapping
from typing import Any

from trameo.blocks.content import Node

# A step gets the block (read only) and returns its attributes at the next version.
type Step = Callable[[Node], Mapping[str, Any]]

VERSION_ATTR = "blockVersion"


def stored_version(node: Node) -> int:
    """The version a block was written with (1 when it says none)."""
    value = (node.get("attrs") or {}).get(VERSION_ATTR)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else 1


def migration_problem(version: int, migrations: Mapping[int, Step]) -> str | None:
    """Why a block's version and steps do not hold together."""
    if version < 1:
        return "has no valid version"
    wrong = sorted(n for n in migrations if not 1 <= n < version)
    if wrong:
        return f"has a migration from version {wrong[0]}, outside 1 to {version - 1}"
    return None


def migrate_block(node: Node, version: int, migrations: Mapping[int, Step]) -> Node:
    """The block brought to `version`, or the block itself when nothing changes."""
    current = stored_version(node)
    steps = [migrations[n] for n in range(current, version) if n in migrations]
    if not steps:
        return node
    attrs: dict[str, Any] = dict(node.get("attrs") or {})
    for step in steps:
        attrs = dict(step({**node, "attrs": attrs}))
    attrs[VERSION_ATTR] = version
    return {**node, "attrs": attrs}


def migrate_tree(node: Node, versions: Mapping[str, tuple[int, Mapping[int, Step]]]) -> Node:
    """A document or block with every block brought to its module's version."""
    known = versions.get(str(node.get("type", "")))
    if known is not None:
        node = migrate_block(node, *known)
    content = node.get("content")
    if not content:
        return node
    children = [migrate_tree(child, versions) for child in content]
    if all(a is b for a, b in zip(children, content, strict=True)):
        return node
    return {**node, "content": children}
