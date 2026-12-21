"""Module packages (#108, ADR 0050): a zip with the manifest at its root.

    trameo-module.json        the manifest (#226)
    dist/index.js …           the client side: the manifest's `client` and the files next
                              to it, served by Trameo
    python/dist/*.whl         the server side: wheels for this Python and platform
    trameo-module.sig         optional: an Ed25519 signature of the content digest

The content digest is the SHA-256 of the sorted lines `<sha-256 of the file>  <path>` of
every file but the signature: it does not depend on how the zip was written. The package's
own SHA-256 identifies what was installed and is checked again at every start.

Everything is checked before anything is stored or run: paths, sizes, the manifest and its
API range, wheels against this Python and platform, entry points, client imports.
"""

import base64
import binascii
import hashlib
import io
import json
import stat
import tempfile
import zipfile
from collections.abc import Iterable
from configparser import ConfigParser
from configparser import Error as ConfigError
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from packaging.tags import sys_tags
from packaging.utils import InvalidWheelFilename, parse_wheel_filename

from trameo.core.modules import (
    JS_SUFFIXES,
    LOADED_JS,
    MANIFEST_FILE,
    Manifest,
    ManifestError,
    core_imports,
    parse_manifest,
    refusal,
)
from trameo.plugins.shared_imports import SharedImportError, rewrite

SIGNATURE_FILE = "trameo-module.sig"
MAX_FILES = 5000
# Ratio between the uncompressed size and the package's limit (zip bombs).
MAX_EXPANSION = 4


class PackageError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Signature:
    """`trusted`: by a key of TRAMEO_MODULES_TRUSTED_KEYS; `unknown`: valid, by another
    key; `none`: unsigned."""

    status: str
    key: str | None = None


@dataclass(frozen=True, slots=True)
class Package:
    manifest: Manifest
    sha256: str
    digest: str
    size: int
    signature: Signature
    warnings: tuple[str, ...] = field(default=())


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def trusted_keys(text: str) -> dict[str, Ed25519PublicKey]:
    """The keys of TRAMEO_MODULES_TRUSTED_KEYS, by their base64 text."""
    keys: dict[str, Ed25519PublicKey] = {}
    for item in text.replace(",", " ").split():
        try:
            keys[item] = Ed25519PublicKey.from_public_bytes(base64.b64decode(item, validate=True))
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"TRAMEO_MODULES_TRUSTED_KEYS: “{item}” is not a key") from exc
    return keys


def _safe_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    path = PurePosixPath(name)
    if (
        not name
        or "\\" in name
        or path.is_absolute()
        or ".." in path.parts
        or any(part in ("", ".") for part in name.rstrip("/").split("/"))
    ):
        raise PackageError(f"unsafe path in the package: “{name}”")
    mode = info.external_attr >> 16
    if stat.S_ISLNK(mode):
        raise PackageError(f"links are not allowed: “{name}”")
    return name


def _files(archive: zipfile.ZipFile, limit: int) -> dict[str, zipfile.ZipInfo]:
    return _checked(archive, limit * MAX_EXPANSION)


def wheel_files(
    wheel: str, inner: zipfile.ZipFile, allowed: int
) -> tuple[dict[str, zipfile.ZipInfo], int]:
    """The files of a wheel inside a package, with the package's own checks (#363): safe
    names, no links, a bounded number of files, at most `allowed` bytes once unpacked.
    Gives the files and their unpacked size."""
    try:
        files = _checked(inner, allowed)
    except PackageError as exc:
        raise PackageError(f"“{wheel}”: {exc}") from exc
    return files, sum(info.file_size for info in files.values())


def wheels_allowed(limit: int) -> int:
    """What all the wheels of a package may take once unpacked (`limit`: the package's)."""
    return limit * MAX_EXPANSION


def _checked(archive: zipfile.ZipFile, allowed: int) -> dict[str, zipfile.ZipInfo]:
    infos = archive.infolist()
    if len(infos) > MAX_FILES:
        raise PackageError(f"too many files (more than {MAX_FILES})")
    files: dict[str, zipfile.ZipInfo] = {}
    total = 0
    for info in infos:
        name = _safe_name(info)
        if info.is_dir():
            continue
        if name in files:
            raise PackageError(f"“{name}” appears twice")
        total += info.file_size
        if total > allowed:
            raise PackageError("the package expands too much")
        files[name] = info
    return files


def content_digest(archive: zipfile.ZipFile, files: Iterable[str]) -> str:
    lines = []
    for name in sorted(files):
        if name == SIGNATURE_FILE:
            continue
        lines.append(f"{hashlib.sha256(archive.read(name)).hexdigest()}  {name}\n")
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def _signature(
    archive: zipfile.ZipFile,
    files: dict[str, zipfile.ZipInfo],
    digest: str,
    keys: dict[str, Ed25519PublicKey],
) -> Signature:
    if SIGNATURE_FILE not in files:
        return Signature("none")
    try:
        data = json.loads(archive.read(SIGNATURE_FILE))
        key_text = str(data["key"])
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(key_text, validate=True))
        key.verify(base64.b64decode(str(data["signature"]), validate=True), digest.encode())
    except InvalidSignature as exc:
        raise PackageError("the signature does not match the package's content") from exc
    except (ValueError, KeyError, TypeError, binascii.Error) as exc:
        raise PackageError(f"{SIGNATURE_FILE} is not a valid signature") from exc
    return Signature("trusted" if key_text in keys else "unknown", key_text)


RESERVED_PACKAGES = frozenset({"trameo", "trameo_module_api"})


def _wheel_entry_points(archive: zipfile.ZipFile, wheel: str) -> dict[str, set[str]]:
    """Entry points declared by a wheel, by group (`name = value` lines → values)."""
    with zipfile.ZipFile(io.BytesIO(archive.read(wheel))) as inner:
        tops = {PurePosixPath(n).parts[0].removesuffix(".py") for n in inner.namelist()}
        if tops & RESERVED_PACKAGES:
            raise PackageError(f"“{wheel}” brings a package of Trameo itself")
        names = [n for n in inner.namelist() if n.endswith(".dist-info/entry_points.txt")]
        found: dict[str, set[str]] = {}
        for name in names:
            parser = ConfigParser(delimiters=("=",), interpolation=None)
            parser.optionxform = str  # type: ignore[assignment,method-assign]
            try:
                parser.read_string(inner.read(name).decode())
            except (ConfigError, UnicodeDecodeError) as exc:
                raise PackageError(f"{wheel}: unreadable entry points") from exc
            for group in parser.sections():
                found.setdefault(group, set()).update(v.strip() for v in parser[group].values())
        return found


def _check_wheels(
    archive: zipfile.ZipFile, files: dict[str, zipfile.ZipInfo], manifest: Manifest, limit: int
) -> None:
    supported = set(sys_tags())
    entry_points: dict[str, set[str]] = {}
    allowed = wheels_allowed(limit)
    for wheel in manifest.wheels:
        if wheel not in files:
            raise PackageError(f"the wheel “{wheel}” is missing from the package")
        try:
            _, _, _, tags = parse_wheel_filename(PurePosixPath(wheel).name)
        except InvalidWheelFilename as exc:
            raise PackageError(f"“{wheel}” is not a wheel name") from exc
        if not tags & supported:
            raise PackageError(f"the wheel “{wheel}” is not built for this Python and platform")
        try:
            with archive.open(wheel) as raw, zipfile.ZipFile(raw) as inner:
                allowed -= wheel_files(wheel, inner, allowed)[1]
        except zipfile.BadZipFile as exc:
            raise PackageError(f"“{wheel}” is not a valid wheel") from exc
        try:
            for group, values in _wheel_entry_points(archive, wheel).items():
                entry_points.setdefault(group, set()).update(values)
        except zipfile.BadZipFile as exc:
            raise PackageError(f"“{wheel}” is not a valid wheel") from exc
    for group, value in (
        ("trameo.blocks", manifest.blocks_entry),
        ("trameo.automations", manifest.automations_entry),
    ):
        if value and value not in entry_points.get(group, set()):
            raise PackageError(f"no wheel declares “{value}” in the “{group}” entry points")


def client_files(manifest: Manifest, files: Iterable[str]) -> list[str]:
    """The client entry and the files next to it (chunks, styles, assets)."""
    if not manifest.client:
        return []
    folder = PurePosixPath(manifest.client).parent
    prefix = "" if str(folder) == "." else f"{folder}/"
    return sorted(
        name
        for name in files
        if name.startswith(prefix)
        and name != SIGNATURE_FILE
        and name != MANIFEST_FILE
        and not name.endswith(".whl")
    )


def read_package(path: Path, *, limit_mb: int, keys: dict[str, Ed25519PublicKey]) -> Package:
    """Checks a package and gives what the administrator must see before installing it."""
    size = path.stat().st_size
    if size > limit_mb * 1024 * 1024:
        raise PackageError(f"the package is larger than {limit_mb} MB")
    try:
        archive = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise PackageError("the file is not a zip package") from exc
    with archive:
        files = _files(archive, limit_mb * 1024 * 1024)
        if MANIFEST_FILE not in files:
            raise PackageError(f"{MANIFEST_FILE} is missing at the root of the package")
        try:
            manifest = parse_manifest(json.loads(archive.read(MANIFEST_FILE)))
        except json.JSONDecodeError as exc:
            raise PackageError(f"{MANIFEST_FILE} is not valid JSON") from exc
        except ManifestError as exc:
            raise PackageError(f"{MANIFEST_FILE}: {exc}") from exc
        refused = refusal(manifest.id, manifest.api)
        if refused:
            raise PackageError(refused)
        if manifest.client and manifest.client not in files:
            raise PackageError(f"the client file “{manifest.client}” is missing")
        _check_wheels(archive, files, manifest, limit_mb * 1024 * 1024)
        for name in client_files(manifest, files):
            if name.endswith(LOADED_JS):
                try:
                    rewrite(archive.read(name).decode())
                except UnicodeDecodeError as exc:
                    raise PackageError(f"“{name}” is not UTF-8 text") from exc
                except SharedImportError as exc:
                    raise PackageError(f"“{name}” {exc}") from exc
        digest = content_digest(archive, files)
        signature = _signature(archive, files, digest, keys)
        warnings = _core_imports(archive, files, manifest)
    return Package(
        manifest=manifest,
        sha256=sha256_file(path),
        digest=digest,
        size=size,
        signature=signature,
        warnings=tuple(warnings),
    )


def _core_imports(
    archive: zipfile.ZipFile, files: dict[str, zipfile.ZipInfo], manifest: Manifest
) -> list[str]:
    """Imports of Trameo's code outside the module API (a warning, not a refusal)."""
    with tempfile.TemporaryDirectory(prefix="trameo-module-") as tmp:
        root = Path(tmp)
        for name in client_files(manifest, files):
            if name.endswith(JS_SUFFIXES):
                target = root / "client" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(name))
        for index, wheel in enumerate(manifest.wheels):
            with zipfile.ZipFile(io.BytesIO(archive.read(wheel))) as inner:
                for info in inner.infolist():
                    inner_path = PurePosixPath(info.filename)
                    if (
                        info.filename.endswith(".py")
                        and not inner_path.is_absolute()
                        and ".." not in inner_path.parts
                    ):
                        target = root / f"wheel{index}" / info.filename
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(inner.read(info))
        return [f"{item} (outside the module API)" for item in core_imports(root)]
