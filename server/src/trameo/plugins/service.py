"""Installing, updating and removing extension modules (#108, ADR 0050).

Only instance administrators get here (the API checks it). Two steps: `inspect` checks a
package and keeps it aside, then shows what the administrator must read; `install` puts
it in place once they have confirmed by typing the module's id. Every change goes to the
audit log and rewrites `state.json`, which makes the server and the worker start again
with the new set of modules (`loader.watch_state`).
"""

import asyncio
import json
import mimetypes
import time
import uuid
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from trameo.blocks.registry import installed_modules as built_in_block_modules
from trameo.core.lru import Lru
from trameo.core.modules import parse_manifest
from trameo.core.network import AddressPolicy, body_pieces, client_for
from trameo.plugins.loader import (
    ACTIVATION,
    PACKAGES,
    Installed,
    package_path,
    write_state,
)
from trameo.plugins.models import ExtensionEvent, ExtensionModule
from trameo.plugins.package import (
    Package,
    PackageError,
    client_files,
    read_package,
    sha256_file,
    trusted_keys,
)
from trameo.plugins.shared_imports import rewrite

PENDING = "pending"
PENDING_HOURS = 24


class ExtensionError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Inspection:
    package: Package
    # The installed version when this is an update, and the permissions it adds.
    installed_version: str | None
    added_permissions: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ModuleInfo:
    row: ExtensionModule
    # "ok", "checksum" (the package changed), "missing", "unreadable", "safe_mode",
    # "disabled" or "restart" (installed or changed since this process started).
    status: str


@dataclass(frozen=True, slots=True)
class ClientModule:
    id: str
    version: str
    sha256: str
    url: str
    styles: tuple[str, ...]
    workspace_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ClientFile:
    body: bytes
    media_type: str


def _now() -> datetime:
    return datetime.now(UTC)


def _file_name(package: Package) -> str:
    m = package.manifest
    return f"{m.id}-{m.version}-{package.sha256[:16]}.zip"


def manifest_json(package: Package) -> dict[str, Any]:
    m = package.manifest
    return {
        "id": m.id,
        "name": m.name,
        "version": m.version,
        "author": m.author,
        "source": m.source,
        "license": m.license,
        "description": m.description,
        "api": m.api,
        "client": m.client,
        "wheels": list(m.wheels),
        "blocks_entry": m.blocks_entry,
        "automations_entry": m.automations_entry,
        "contributes": {
            "blocks": list(m.contributes.blocks),
            "marks": list(m.contributes.marks),
            "triggers": list(m.contributes.triggers),
            "conditions": list(m.contributes.conditions),
            "actions": list(m.contributes.actions),
        },
        "permissions": list(m.permissions),
        "translations": list(m.translations),
    }


class ExtensionService:
    def __init__(
        self,
        engine: AsyncEngine,
        modules_dir: Path,
        *,
        max_mb: int,
        trusted: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._engine = engine
        self.modules_dir = modules_dir
        self.max_mb = max_mb
        self.keys = trusted_keys(trusted)
        self._transport = transport

    # --- Receiving a package -------------------------------------------------------------

    def _pending_dir(self) -> Path:
        folder = self.modules_dir / PENDING
        folder.mkdir(parents=True, exist_ok=True)
        limit = time.time() - PENDING_HOURS * 3600
        for old in folder.glob("*.zip"):
            if old.stat().st_mtime < limit:
                old.unlink(missing_ok=True)
        return folder

    def new_upload(self) -> Path:
        """Where to write a package being received (kept a day at most)."""
        return self._pending_dir() / f".upload-{uuid.uuid4().hex}.zip"

    async def download(self, url: str) -> Path:
        """A package given by its address: HTTPS only, through the address guard."""
        parts = urlsplit(url.strip())
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ExtensionError("bad_url", "give an https:// address")
        limit = self.max_mb * 1024 * 1024
        target = self._pending_dir() / f".upload-{uuid.uuid4().hex}.zip"
        try:
            async with (
                client_for(AddressPolicy.restricted([]), self._transport) as client,
                client.stream("GET", url.strip()) as response,
            ):
                if response.status_code != 200:
                    raise ExtensionError(
                        "download_failed", f"the server answered {response.status_code}"
                    )
                size = 0
                with target.open("wb") as handle:
                    async for chunk in body_pieces(response):
                        size += len(chunk)
                        if size > limit:
                            raise ExtensionError(
                                "too_large", f"the package is larger than {self.max_mb} MB"
                            )
                        handle.write(chunk)
        except ExtensionError:
            target.unlink(missing_ok=True)
            raise
        except (httpx.HTTPError, OSError) as exc:
            target.unlink(missing_ok=True)
            raise ExtensionError("download_failed", "the package could not be downloaded") from exc
        return target

    def _keep(self, received: Path) -> tuple[Package, Path]:
        try:
            package = read_package(received, limit_mb=self.max_mb, keys=self.keys)
        except PackageError as exc:
            received.unlink(missing_ok=True)
            raise ExtensionError("invalid_package", str(exc)) from exc
        kept = received.with_name(f"{package.sha256}.zip")
        received.replace(kept)
        return package, kept

    async def inspect(self, received: Path) -> Inspection:
        """Checks a received package and keeps it aside under its checksum."""
        package, kept = await asyncio.to_thread(self._keep, received)
        current = await self.get(package.manifest.id)
        try:
            await self._check_conflicts(package, current)
        except ExtensionError:
            await asyncio.to_thread(kept.unlink, missing_ok=True)
            raise
        added = tuple(
            p
            for p in package.manifest.permissions
            if current is None or p not in current.permissions
        )
        return Inspection(
            package=package,
            installed_version=current.version if current else None,
            added_permissions=added,
        )

    async def _check_conflicts(self, package: Package, current: ExtensionModule | None) -> None:
        m = package.manifest
        built_in = built_in_block_modules()
        if m.id in {module.id for module in built_in}:
            raise ExtensionError("conflict", f"“{m.id}” is the id of a module built into Trameo")
        taken: dict[str, str] = {}
        for module in built_in:
            for block in module.blocks:
                taken[block.type] = module.id
            for mark in module.marks:
                taken[mark.type] = module.id
        for row in await self.modules():
            if row.id == m.id:
                continue
            contributes = (row.manifest or {}).get("contributes") or {}
            for name in [*contributes.get("blocks", []), *contributes.get("marks", [])]:
                taken[str(name)] = row.id
        for name in (*m.contributes.blocks, *m.contributes.marks):
            owner = taken.get(name)
            if owner is not None and owner != m.id:
                raise ExtensionError(
                    "conflict", f"the block or mark “{name}” is already declared by “{owner}”"
                )
        if current is not None and current.sha256 == package.sha256:
            raise ExtensionError("already_installed", "this package is already installed")

    # --- Changing what is installed ----------------------------------------------------

    def _place(self, pending: Path, file: str) -> None:
        folder = self.modules_dir / PACKAGES
        folder.mkdir(parents=True, exist_ok=True)
        pending.replace(folder / file)

    async def install(self, sha256: str, confirm: str, actor: UUID) -> ExtensionModule:
        if len(sha256) != 64 or not all(c in "0123456789abcdef" for c in sha256):
            raise ExtensionError("not_found", "no such package received")
        pending = self.modules_dir / PENDING / f"{sha256}.zip"
        if not pending.is_file():
            raise ExtensionError("not_found", "no such package received, or it expired")
        try:
            package = await asyncio.to_thread(
                read_package, pending, limit_mb=self.max_mb, keys=self.keys
            )
        except PackageError as exc:
            raise ExtensionError("invalid_package", str(exc)) from exc
        if package.sha256 != sha256:
            raise ExtensionError("not_found", "the package changed since it was checked")
        m = package.manifest
        if confirm.strip() != m.id:
            raise ExtensionError("confirm", f"type “{m.id}” to confirm")
        current = await self.get(m.id)
        await self._check_conflicts(package, current)
        file = _file_name(package)
        await asyncio.to_thread(self._place, pending, file)
        now = _now()
        values: dict[str, Any] = {
            "name": m.name,
            "version": m.version,
            "author": m.author,
            "source": m.source,
            "license": m.license,
            "description": m.description,
            "api": m.api,
            "manifest": {**manifest_json(package), "file": file},
            "permissions": list(m.permissions),
            "sha256": package.sha256,
            "size": package.size,
            "signature": package.signature.status,
            "signer": package.signature.key,
            "updated_at": now,
        }
        async with self._engine.begin() as conn:
            if current is None:
                await conn.execute(
                    insert(ExtensionModule).values(
                        id=m.id, installed_by=actor, installed_at=now, **values
                    )
                )
            else:
                await conn.execute(
                    update(ExtensionModule).where(ExtensionModule.id == m.id).values(**values)
                )
            await conn.execute(
                insert(ExtensionEvent).values(
                    module_id=m.id,
                    action="update" if current else "install",
                    actor_id=actor,
                    version=m.version,
                    sha256=package.sha256,
                    details={
                        "signature": package.signature.status,
                        **({"from": current.version} if current else {}),
                        "permissions": list(m.permissions),
                    },
                )
            )
        if current is not None:
            old = (current.manifest or {}).get("file")
            if old and old != file:
                package_path(self.modules_dir, str(old)).unlink(missing_ok=True)
        await self.write_state()
        row = await self.get(m.id)
        if row is None:
            raise ExtensionError("not_found", "no such module")
        return row

    async def configure(
        self,
        module_id: str,
        actor: UUID,
        *,
        enabled: bool | None = None,
        workspace_ids: list[str] | None = None,
    ) -> ExtensionModule:
        current = await self.get(module_id)
        if current is None:
            raise ExtensionError("not_found", "no such module")
        events: list[tuple[str, dict[str, Any]]] = []
        values: dict[str, Any] = {}
        if enabled is not None and enabled != current.enabled:
            values["enabled"] = enabled
            events.append(("enable" if enabled else "disable", {}))
        if workspace_ids is not None:
            cleaned = sorted({str(UUID(w)) for w in workspace_ids})
            if cleaned != sorted(current.workspace_ids or []):
                values["workspace_ids"] = cleaned
                events.append(("scope", {"workspace_ids": cleaned}))
        if not values:
            return current
        async with self._engine.begin() as conn:
            await conn.execute(
                update(ExtensionModule)
                .where(ExtensionModule.id == module_id)
                .values(updated_at=_now(), **values)
            )
            for action, details in events:
                await conn.execute(
                    insert(ExtensionEvent).values(
                        module_id=module_id,
                        action=action,
                        actor_id=actor,
                        version=current.version,
                        sha256=current.sha256,
                        details=details,
                    )
                )
        await self.write_state()
        row = await self.get(module_id)
        if row is None:
            raise ExtensionError("not_found", "no such module")
        return row

    async def remove(
        self, module_id: str, confirm: str, actor: UUID, details: dict[str, Any]
    ) -> None:
        current = await self.get(module_id)
        if current is None:
            raise ExtensionError("not_found", "no such module")
        if confirm.strip() != module_id:
            raise ExtensionError("confirm", f"type “{module_id}” to confirm")
        async with self._engine.begin() as conn:
            await conn.execute(delete(ExtensionModule).where(ExtensionModule.id == module_id))
            await conn.execute(
                insert(ExtensionEvent).values(
                    module_id=module_id,
                    action="remove",
                    actor_id=actor,
                    version=current.version,
                    sha256=current.sha256,
                    details=details,
                )
            )
        file = (current.manifest or {}).get("file")
        if file:
            package_path(self.modules_dir, str(file)).unlink(missing_ok=True)
        await self.write_state()

    async def write_state(self) -> None:
        rows = await self.modules()
        write_state(
            self.modules_dir,
            [
                Installed(
                    id=row.id,
                    version=row.version,
                    sha256=row.sha256,
                    file=str((row.manifest or {}).get("file", "")),
                    workspace_ids=tuple(row.workspace_ids or []),
                )
                for row in rows
                if row.enabled
            ],
        )

    # --- Reading ------------------------------------------------------------------------

    async def modules(self) -> list[ExtensionModule]:
        async with self._engine.connect() as conn:
            result = await conn.execute(select(ExtensionModule).order_by(ExtensionModule.name))
            return [ExtensionModule(**dict(r._mapping)) for r in result]

    async def allows(self, module_id: str, workspace_id: UUID) -> bool:
        """Whether a module may be used in a workspace: enabled, and not limited to other
        workspaces. A module the server does not manage (installed with Trameo) may."""
        found = await self.get(module_id)
        if found is None:
            return True
        allowed = found.workspace_ids or []
        return found.enabled and (not allowed or str(workspace_id) in allowed)

    async def get(self, module_id: str) -> ExtensionModule | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(select(ExtensionModule).where(ExtensionModule.id == module_id))
            ).first()
        return ExtensionModule(**dict(row._mapping)) if row else None

    async def events(self, limit: int = 200) -> list[ExtensionEvent]:
        async with self._engine.connect() as conn:
            result = await conn.execute(
                select(ExtensionEvent).order_by(ExtensionEvent.at.desc()).limit(limit)
            )
            return [ExtensionEvent(**dict(r._mapping)) for r in result]

    def status(self, row: ExtensionModule) -> str:
        """Whether this process runs the module as it is installed."""
        if ACTIVATION.safe_mode:
            return "safe_mode"
        if not row.enabled:
            return "disabled"
        error = (ACTIVATION.errors or {}).get(row.id)
        if error:
            return error
        file = (row.manifest or {}).get("file")
        path = package_path(self.modules_dir, str(file)) if file else None
        if path is None or not path.is_file():
            return "missing"
        if _cached_sha(path, path.stat().st_mtime_ns) != row.sha256:
            return "checksum"
        if row.id not in ACTIVATION.loaded:
            return "restart"
        return "ok"

    async def infos(self) -> list[ModuleInfo]:
        return [ModuleInfo(row, self.status(row)) for row in await self.modules()]

    async def client_modules(self) -> list[ClientModule]:
        """The modules the devices load: enabled, with a client side, running here."""
        found: list[ClientModule] = []
        for row in await self.modules():
            client = (row.manifest or {}).get("client")
            if not client or self.status(row) != "ok":
                continue
            base = f"/api/v1/modules/files/{row.id}/{row.sha256[:16]}"
            package = package_path(self.modules_dir, str((row.manifest or {}).get("file")))
            found.append(
                ClientModule(
                    id=row.id,
                    version=row.version,
                    sha256=row.sha256,
                    url=f"{base}/{client}",
                    styles=tuple(f"{base}/{name}" for name in _styles(package, row.sha256)),
                    workspace_ids=tuple(row.workspace_ids or []),
                )
            )
        return found

    async def client_file(self, module_id: str, tag: str, path: str) -> ClientFile:
        row = await self.get(module_id)
        if row is None or row.sha256[:16] != tag or self.status(row) != "ok":
            raise ExtensionError("not_found", "no such file")
        file = (row.manifest or {}).get("file")
        package = package_path(self.modules_dir, str(file))
        return _client_file(package, row.sha256, path)


@lru_cache(maxsize=64)
def _cached_sha(path: Path, mtime_ns: int) -> str:
    del mtime_ns  # part of the cache key: a changed file is read again
    return sha256_file(path)


@lru_cache(maxsize=64)
def _styles(package: Path, sha256: str) -> tuple[str, ...]:
    """The stylesheets of a module's client side, loaded with it."""
    del sha256
    with zipfile.ZipFile(package) as archive:
        manifest = parse_manifest(json.loads(archive.read("trameo-module.json")))
        return tuple(n for n in client_files(manifest, archive.namelist()) if n.endswith(".css"))


# Client files kept in memory, by package, checksum and path (#577): bounded by their size,
# since a module may carry large files. One larger than the bound is read at each request.
CLIENT_FILES_BYTES = 32 * 1024 * 1024
_client_files: Lru[tuple[Path, str, str], ClientFile] = Lru(
    CLIENT_FILES_BYTES, weight=lambda file: len(file.body)
)


def _client_file(package: Path, sha256: str, path: str) -> ClientFile:
    """A file of the client side, shared imports rewritten for `.js`. `sha256` keys the cache
    to the installed package."""
    key = (package, sha256, path)
    found = _client_files.get(key)
    if found is not None:
        return found
    return _client_files.put(key, _read_client_file(package, path))


def _read_client_file(package: Path, path: str) -> ClientFile:
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts:
        raise ExtensionError("not_found", "no such file")
    with zipfile.ZipFile(package) as archive:
        manifest = parse_manifest(json.loads(archive.read("trameo-module.json")))
        if path not in client_files(manifest, archive.namelist()):
            raise ExtensionError("not_found", "no such file")
        body = archive.read(path)
    media_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
    if path.endswith((".js", ".mjs")):
        body = rewrite(body.decode()).encode()
        media_type = "text/javascript"
    return ClientFile(body=body, media_type=media_type)
