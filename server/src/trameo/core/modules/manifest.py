"""The manifest of an extension module, `trameo-module.json` (#226, ADR 0048).

The installer (#108) shows it to the administrator before anything runs: who made the
module, where it comes from, what it adds and the permissions it asks for. The same rules
are checked on the client (`@trameo/module-api`).
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from trameo.core.modules.version import RangeError, check_range

MANIFEST_FILE = "trameo-module.json"
# Permissions a module may declare. Informative in this version: shown and recorded, not
# enforced (#108).
PERMISSIONS: dict[str, str] = {
    "network": "calls services outside Trameo",
    "files": "reads or adds attached files",
    "notifications": "notifies members",
    "pages": "reads and changes pages beyond the one it is used in",
    "workspaces": "reads other workspaces",
    "secrets": "stores secrets (keys, tokens)",
}
_ID = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
_TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_ENTRY = re.compile(r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")
_LANG = re.compile(r"^[a-z]{2}(?:-[A-Z]{2})?$")
_RESERVED = {"core", "trameo", "x"}


class ManifestError(ValueError):
    """The manifest does not follow the rules: `where` names the field."""

    def __init__(self, where: str, message: str) -> None:
        super().__init__(f"{where}: {message}")
        self.where = where
        self.message = message


@dataclass(frozen=True, slots=True)
class Contributions:
    blocks: tuple[str, ...] = ()
    marks: tuple[str, ...] = ()
    triggers: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    actions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Manifest:
    id: str
    name: str
    version: str
    author: str
    source: str
    license: str
    api: str
    description: str = ""
    # Client entry point: an ES module, relative to the module's folder.
    client: str | None = None
    # Server side: wheels bundled with the module, and the entry points they declare
    # (`package.module:object`).
    wheels: tuple[str, ...] = ()
    blocks_entry: str | None = None
    automations_entry: str | None = None
    contributes: Contributions = field(default_factory=Contributions)
    permissions: tuple[str, ...] = ()
    translations: tuple[str, ...] = ()


def _text(data: dict[str, Any], name: str, *, required: bool = True, limit: int = 200) -> str:
    value = data.get(name)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(name, "a text is expected")
    if len(value) > limit:
        raise ManifestError(name, f"at most {limit} characters")
    return value.strip()


def _names(data: Any, where: str, pattern: re.Pattern[str]) -> tuple[str, ...]:
    if data is None:
        return ()
    if not isinstance(data, list) or not all(isinstance(v, str) for v in data):
        raise ManifestError(where, "a list of texts is expected")
    for value in data:
        if not pattern.match(value):
            raise ManifestError(where, f"“{value}” is not valid")
    if len(set(data)) != len(data):
        raise ManifestError(where, "a name appears twice")
    return tuple(data)


def _relative(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value or value.startswith("/") or "\\" in value:
        raise ManifestError(where, "a path relative to the module is expected")
    if any(part in ("", ".", "..") for part in value.split("/")):
        raise ManifestError(where, "a path relative to the module is expected")
    return value


def parse_manifest(data: Any) -> Manifest:
    """A manifest from its JSON; raises `ManifestError`."""
    if not isinstance(data, dict):
        raise ManifestError("manifest", "an object is expected")
    module_id = _text(data, "id", limit=40)
    if not _ID.match(module_id) or module_id in _RESERVED:
        raise ManifestError("id", "lowercase letters, digits and hyphens, not a reserved name")
    version = _text(data, "version", limit=40)
    if not _SEMVER.match(version):
        raise ManifestError("version", "a version like 1.2.3 is expected")
    source = _text(data, "source", limit=500)
    if not source.startswith("https://"):
        raise ManifestError("source", "an https:// address is expected")
    api = _text(data, "api", limit=60)
    try:
        check_range(api)
    except RangeError as exc:
        raise ManifestError("api", str(exc)) from None

    client = data.get("client")
    client_entry = None if client is None else _relative(client, "client")
    server = data.get("server") or {}
    if not isinstance(server, dict):
        raise ManifestError("server", "an object is expected")
    wheels = server.get("wheels") or []
    if not isinstance(wheels, list):
        raise ManifestError("server.wheels", "a list of paths is expected")
    wheel_paths = tuple(_relative(w, "server.wheels") for w in wheels)
    if not all(w.endswith(".whl") for w in wheel_paths):
        raise ManifestError("server.wheels", "Python wheels (.whl) are expected")
    entries: dict[str, str | None] = {}
    for name in ("blocks", "automations"):
        value = server.get(name)
        if value is not None and (not isinstance(value, str) or not _ENTRY.match(value)):
            raise ManifestError(f"server.{name}", "an entry point like package.module:object")
        entries[name] = value
    if (entries["blocks"] or entries["automations"]) and not wheel_paths:
        raise ManifestError("server.wheels", "the server side comes in a wheel")

    contributes = data.get("contributes") or {}
    if not isinstance(contributes, dict):
        raise ManifestError("contributes", "an object is expected")
    automations = contributes.get("automations") or {}
    if not isinstance(automations, dict):
        raise ManifestError("contributes.automations", "an object is expected")
    entry_id = re.compile(rf"^x\.{re.escape(module_id)}\.[a-z0-9_.-]+$")
    contributions = Contributions(
        blocks=_names(contributes.get("blocks"), "contributes.blocks", _TYPE),
        marks=_names(contributes.get("marks"), "contributes.marks", _TYPE),
        triggers=_names(automations.get("triggers"), "contributes.automations.triggers", entry_id),
        conditions=_names(
            automations.get("conditions"), "contributes.automations.conditions", entry_id
        ),
        actions=_names(automations.get("actions"), "contributes.automations.actions", entry_id),
    )
    if client_entry is None and not wheel_paths:
        raise ManifestError("manifest", "a client or a server side is expected")
    permissions = _names(data.get("permissions"), "permissions", re.compile(r"^[a-z]+$"))
    unknown = [p for p in permissions if p not in PERMISSIONS]
    if unknown:
        raise ManifestError("permissions", f"unknown: {', '.join(unknown)}")
    return Manifest(
        id=module_id,
        name=_text(data, "name", limit=80),
        version=version,
        author=_text(data, "author", limit=120),
        source=source,
        license=_text(data, "license", limit=60),
        api=api,
        description=_text(data, "description", required=False, limit=500),
        client=client_entry,
        wheels=wheel_paths,
        blocks_entry=entries["blocks"],
        automations_entry=entries["automations"],
        contributes=contributions,
        permissions=permissions,
        translations=_names(data.get("translations"), "translations", _LANG),
    )


def read_manifest(folder: Path) -> Manifest:
    """The manifest of a module's folder; raises `ManifestError`."""
    path = folder / MANIFEST_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ManifestError("manifest", f"{MANIFEST_FILE} is missing") from None
    except (OSError, ValueError) as exc:
        raise ManifestError("manifest", f"unreadable: {exc}") from None
    return parse_manifest(data)
