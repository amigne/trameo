"""Building and signing module packages (#108): `trameo module pack | keygen | sign`.

`pack` puts in a zip the manifest of a module's folder and the files it names: the client
entry with the files next to it, and the wheels. `sign` adds `trameo-module.sig`, an
Ed25519 signature of the content digest (`package.content_digest`), made with a key from
`keygen`. An administrator trusts a key by adding its public part to
TRAMEO_MODULES_TRUSTED_KEYS.
"""

import base64
import json
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from trameo.core.modules import MANIFEST_FILE, read_manifest
from trameo.plugins.package import SIGNATURE_FILE, client_files, content_digest

# Fixed date for every entry: the same files give the same zip.
_DATE = (2026, 1, 1, 0, 0, 0)


def _entry(archive: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=_DATE)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    archive.writestr(info, data)


def pack(folder: Path, output: Path | None = None) -> Path:
    """The package of a module's folder (its manifest must name built files)."""
    manifest = read_manifest(folder)
    names: list[str] = []
    if manifest.client:
        if not (folder / manifest.client).is_file():
            raise FileNotFoundError(f"{manifest.client} is missing: build the client first")
        client_root = (folder / manifest.client).parent
        names += [
            name
            for name in client_files(
                manifest,
                (p.relative_to(folder).as_posix() for p in client_root.rglob("*") if p.is_file()),
            )
        ]
    for wheel in manifest.wheels:
        if not (folder / wheel).is_file():
            raise FileNotFoundError(f"{wheel} is missing: build the wheel first")
        names.append(wheel)
    output = output or folder / f"{manifest.id}-{manifest.version}.zip"
    with zipfile.ZipFile(output, "w") as archive:
        _entry(archive, MANIFEST_FILE, (folder / MANIFEST_FILE).read_bytes())
        for name in sorted(set(names)):
            _entry(archive, name, (folder / name).read_bytes())
    return output


def keygen() -> tuple[str, str]:
    """A new signing key: (private key in PEM, public key in base64)."""
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return private, base64.b64encode(public).decode()


def sign(package: Path, private_pem: bytes) -> str:
    """Adds (or replaces) the signature of a package; returns the public key."""
    key = serialization.load_pem_private_key(private_pem, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("not an Ed25519 key")
    with zipfile.ZipFile(package) as archive:
        entries = {
            info.filename: archive.read(info)
            for info in archive.infolist()
            if not info.is_dir() and info.filename != SIGNATURE_FILE
        }
        digest = content_digest(archive, entries)
    public = base64.b64encode(
        key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    ).decode()
    signature = base64.b64encode(key.sign(digest.encode())).decode()
    with zipfile.ZipFile(package, "w") as archive:
        for name, data in entries.items():
            _entry(archive, name, data)
        sealed = json.dumps({"key": public, "signature": signature}).encode()
        _entry(archive, SIGNATURE_FILE, sealed)
    return public
