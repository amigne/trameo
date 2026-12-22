"""Encryption of backups with age (#590, ADR 0058).

Backups are sealed with the `age` command (https://age-encryption.org), for the recipients
of `TRAMEO_BACKUP_RECIPIENTS`: post-quantum ones only (`age1pq1…`, hybrid ML-KEM-768 +
X25519, or `age1tagpq1…` for a hardware key). The server reads its backups back only when
it is given an identity (`TRAMEO_BACKUP_IDENTITY`): without it, it seals but cannot open.

A sealed file is a plain age file: `age -d -i key.txt db.dump.age > db.dump` opens it
without Trameo. The content goes through the command as a stream; the identity through a
pipe, never through a file or the command line.
"""

import hashlib
import os
import re
import secrets
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from trameo.backup.crypto import CryptoError

MODE = "age"
DUMP_SUFFIX = ".age"
# Payload chunks of age (STREAM): 64 KiB, each with a 16-byte tag, after a 16-byte nonce.
_CHUNK = 64 * 1024
_TAG = 16
_NONCE = 16
_READ = 1024 * 1024
# Post-quantum recipients only: a classic one (X25519, P-256) would let the backup be
# opened by breaking it alone.
RECIPIENT_PREFIXES = ("age1pq1", "age1tagpq1")
IDENTITY_PREFIX = "AGE-SECRET-KEY-PQ-1"
_BECH32 = re.compile(r"^[a-z0-9]+1[02-9ac-hj-np-z]+$")
_IDENTITY = re.compile(r"^AGE-SECRET-KEY-PQ-1[02-9AC-HJ-NP-Z]+$")


def parse_recipients(text: str) -> tuple[str, ...]:
    """Recipients of `TRAMEO_BACKUP_RECIPIENTS`: separated by commas, spaces or lines."""
    recipients = tuple(dict.fromkeys(r for r in re.split(r"[\s,]+", text.strip()) if r))
    if not recipients:
        raise CryptoError("TRAMEO_BACKUP_RECIPIENTS: no recipient")
    for recipient in recipients:
        if not recipient.startswith(RECIPIENT_PREFIXES) or not _BECH32.match(recipient):
            if recipient.startswith("age1"):
                raise CryptoError(
                    "TRAMEO_BACKUP_RECIPIENTS: only post-quantum recipients (age1pq1…) are"
                    f" accepted, not {recipient[:12]}…"
                )
            raise CryptoError(f"TRAMEO_BACKUP_RECIPIENTS: not an age recipient: {recipient[:12]}…")
    return recipients


def parse_identity(text: str) -> str:
    """The identity of `TRAMEO_BACKUP_IDENTITY`: the `AGE-SECRET-KEY-PQ-1…` line, comments
    of an `age-keygen` file left out."""
    lines = [
        line.strip()
        for line in text.strip().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if len(lines) != 1 or not _IDENTITY.match(lines[0]):
        raise CryptoError(
            f"TRAMEO_BACKUP_IDENTITY: expected one post-quantum identity ({IDENTITY_PREFIX}…)"
        )
    return lines[0]


def _command(age: str) -> list[str]:
    return shlex.split(age)


def _failure(what: str, stderr: bytes) -> CryptoError:
    detail = stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
    return CryptoError(f"{what}: {' / '.join(detail) or 'age failed'}")


def _run_tool(args: list[str], stdin: bytes = b"") -> bytes:
    try:
        done = subprocess.run(args, input=stdin, capture_output=True, check=False, timeout=60)  # noqa: S603
    except FileNotFoundError:
        raise CryptoError(f"{args[0]} not found: install age 1.3 or later") from None
    if done.returncode != 0:
        raise _failure(Path(args[0]).name, done.stderr)
    return done.stdout


def new_identity(keygen: str = "age-keygen") -> tuple[str, str]:
    """A new post-quantum identity and its recipient."""
    out = _run_tool([*_command(keygen), "-pq"]).decode()
    identity = parse_identity(out)
    return identity, recipient_of(identity, keygen)


def recipient_of(identity: str, keygen: str = "age-keygen") -> str:
    out = _run_tool([*_command(keygen), "-y"], (identity + "\n").encode()).decode()
    return out.strip().splitlines()[0]


@dataclass(frozen=True, slots=True)
class AgeSealer:
    """Seals with age for the recipients; opens with the identity, when given."""

    recipients: tuple[str, ...]
    identity: str | None = field(default=None, repr=False)
    age: str = "age"
    _header: list[int] = field(default_factory=list, repr=False, compare=False)

    @property
    def key_id(self) -> str:
        """Names the recipients (written in the manifest and the files' names)."""
        seen = "\n".join(sorted(self.recipients)).encode()
        return hashlib.sha256(b"age\n" + seen).hexdigest()[:16]

    @property
    def can_open(self) -> bool:
        return self.identity is not None

    @property
    def mode_name(self) -> str:
        return MODE

    def check(self, keygen: str = "age-keygen") -> None:
        """Checks that age is installed and that the identity opens what is sealed."""
        version = _run_tool([*_command(self.age), "--version"]).decode().strip()
        major, minor = [*re.findall(r"\d+", version), "0", "0"][:2]
        if (int(major), int(minor)) < (1, 3):
            raise CryptoError(f"age {version}: version 1.3 or later is needed")
        if self.identity is not None and recipient_of(self.identity, keygen) not in self.recipients:
            raise CryptoError("TRAMEO_BACKUP_IDENTITY is not one of TRAMEO_BACKUP_RECIPIENTS")

    def _seal_args(self, target: Path | None) -> list[str]:
        args = _command(self.age)
        for recipient in self.recipients:
            args += ["-r", recipient]
        return args if target is None else [*args, "-o", str(target)]

    def header_size(self) -> int:
        """Size of the header for these recipients: the same for every file."""
        if not self._header:
            try:
                done = subprocess.run(  # noqa: S603
                    self._seal_args(None),
                    input=b"",
                    capture_output=True,
                    check=False,
                    timeout=60,
                )
            except FileNotFoundError:
                raise CryptoError("age not found: install age 1.3 or later") from None
            if done.returncode != 0:
                raise _failure("age", done.stderr)
            self._header.append(len(done.stdout) - _NONCE - _TAG)
        return self._header[0]

    def sealed_size(self, size: int) -> int:
        """Size of a sealed file holding `size` bytes."""
        chunks = max(1, -(-size // _CHUNK))
        return self.header_size() + _NONCE + size + chunks * _TAG

    def dump_name(self, clear: str) -> str:
        return clear + DUMP_SUFFIX

    def seal_file(self, source: Path, target: Path) -> str:
        """Seals a file through a temporary one; returns the digest of the clear content."""
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
        digest = hashlib.sha256()
        try:
            try:
                proc = subprocess.Popen(  # noqa: S603
                    self._seal_args(tmp),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
            except FileNotFoundError:
                raise CryptoError("age not found: install age 1.3 or later") from None
            if proc.stdin is None or proc.stderr is None:
                raise CryptoError("age: no pipe")
            try:
                with source.open("rb") as src:
                    while chunk := src.read(_READ):
                        digest.update(chunk)
                        proc.stdin.write(chunk)
            except BrokenPipeError:
                pass
            finally:
                proc.stdin.close()
            err = proc.stderr.read()
            if proc.wait() != 0:
                raise _failure("age", err)
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
        return digest.hexdigest()

    def open_file(self, source: Path, target: Path | None) -> str:
        """Opens a sealed file into `target` (or only checks it); returns the digest of the
        clear content. Raises `CryptoError` for a file changed, cut or sealed for others."""
        if self.identity is None:
            raise CryptoError("the identity is needed to read this backup back")
        if target is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
        tmp = (
            None
            if target is None
            else target.with_name(f".{target.name}.{secrets.token_hex(4)}.tmp")
        )
        read, write = os.pipe()
        digest = hashlib.sha256()
        try:
            try:
                proc = subprocess.Popen(  # noqa: S603
                    [*_command(self.age), "-d", "-i", f"/dev/fd/{read}", str(source)],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    pass_fds=(read,),
                )
            except FileNotFoundError:
                raise CryptoError("age not found: install age 1.3 or later") from None
            finally:
                os.close(read)
            with os.fdopen(write, "wb") as identity:
                identity.write((self.identity + "\n").encode())
            write = -1
            if proc.stdout is None or proc.stderr is None:
                raise CryptoError("age: no pipe")
            out = tmp.open("wb") if tmp is not None else None
            try:
                while chunk := proc.stdout.read(_READ):
                    digest.update(chunk)
                    if out is not None:
                        out.write(chunk)
            finally:
                if out is not None:
                    out.close()
            err = proc.stderr.read()
            if proc.wait() != 0:
                raise _failure("sealed file changed, cut, or sealed for other recipients", err)
            if tmp is not None and target is not None:
                os.replace(tmp, target)
        finally:
            if write != -1:
                os.close(write)
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        return digest.hexdigest()


def age_sealer_from(
    recipients: str | None, identity: str | None, age: str = "age"
) -> AgeSealer | None:
    """The age sealer the settings give, or None. Raises `CryptoError` for settings that
    do not fit (`check` then runs age itself)."""
    if not recipients:
        if identity:
            raise CryptoError("TRAMEO_BACKUP_IDENTITY needs TRAMEO_BACKUP_RECIPIENTS")
        return None
    return AgeSealer(
        parse_recipients(recipients), parse_identity(identity) if identity else None, age
    )
