"""Loading the installed extension modules at start (#108, ADR 0050).

The modules volume holds the packages and `state.json`, written by the installer after each
change: the modules to load, with the SHA-256 of their package. At start, the server and
the worker check each package against it, unpack its wheels into a folder of their own
(never reused, so that what runs is always what was checked) and add them to `sys.path`:
the entry points `trameo.blocks` and `trameo.automations` then find them like the modules
built into the image.

A package whose checksum no longer matches is not loaded; the administrator sees why.
Safe mode (`TRAMEO_MODULES_SAFE_MODE`) loads none, so that a module that breaks the start
can be removed.

After a change, both processes stop by themselves (`watch_state`) and Docker starts them
again: Python cannot unload a module's code.
"""

import json
import logging
import os
import signal
import sys
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from trameo.plugins.package import sha256_file, wheel_files, wheels_allowed

log = logging.getLogger(__name__)

STATE_FILE = "state.json"
PACKAGES = "packages"


@dataclass(frozen=True, slots=True)
class Installed:
    """A module to load, as the installer wrote it in `state.json`."""

    id: str
    version: str
    sha256: str
    file: str
    workspace_ids: tuple[str, ...] = ()


@dataclass(slots=True)
class Activation:
    safe_mode: bool = False
    # Module id → why it was not loaded (absent: loaded).
    errors: dict[str, str] | None = None
    loaded: tuple[str, ...] = ()
    done: bool = False

    def reset(self) -> None:
        """Forgets what was loaded (tests)."""
        self.safe_mode = False
        self.errors = None
        self.loaded = ()
        self.done = False


ACTIVATION = Activation()
_lock = threading.Lock()


def package_path(modules_dir: Path, file: str) -> Path:
    return modules_dir / PACKAGES / file


def read_state(modules_dir: Path) -> list[Installed]:
    path = modules_dir / STATE_FILE
    try:
        data: Any = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        log.error("modules: %s is unreadable: %s", path, exc)
        return []
    found: list[Installed] = []
    for item in data.get("modules", []) if isinstance(data, dict) else []:
        try:
            found.append(
                Installed(
                    id=str(item["id"]),
                    version=str(item["version"]),
                    sha256=str(item["sha256"]),
                    file=str(item["file"]),
                    workspace_ids=tuple(str(w) for w in item.get("workspace_ids", [])),
                )
            )
        except KeyError, TypeError:
            log.error("modules: an entry of %s is incomplete", path)
    return found


def write_state(modules_dir: Path, modules: list[Installed]) -> None:
    """Written whole then renamed: a process never reads half of it."""
    modules_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "modules": [
            {
                "id": m.id,
                "version": m.version,
                "sha256": m.sha256,
                "file": m.file,
                "workspace_ids": list(m.workspace_ids),
            }
            for m in modules
        ]
    }
    temporary = modules_dir / f".{STATE_FILE}.{os.getpid()}"
    temporary.write_text(json.dumps(data, indent=2) + "\n", "utf-8")
    temporary.replace(modules_dir / STATE_FILE)


def _unpack_wheels(package: Path, wheels: list[str], target: Path, limit_mb: int) -> None:
    """Unpacks the wheels, checked as at install (#363): a package changed on disk since
    is refused by its checksum, but the checks do not rely on it."""
    allowed = wheels_allowed(limit_mb * 1024 * 1024)
    with zipfile.ZipFile(package) as archive:
        for wheel in wheels:
            with archive.open(wheel) as raw, zipfile.ZipFile(raw) as inner:
                files, size = wheel_files(wheel, inner, allowed)
                allowed -= size
                for info in files.values():
                    inner.extract(info, target)


def activate(modules_dir: Path, *, safe_mode: bool, limit_mb: int = 50) -> Activation:
    """Checks and adds the installed modules to `sys.path`, once per process."""
    with _lock:
        if ACTIVATION.done:
            return ACTIVATION
        ACTIVATION.done = True
        ACTIVATION.safe_mode = safe_mode
        ACTIVATION.errors = {}
        if safe_mode:
            log.warning("modules: safe mode, no extension module is loaded")
            return ACTIVATION
        installed = read_state(modules_dir)
        if not installed:
            return ACTIVATION
        runtime = Path(tempfile.mkdtemp(prefix="trameo-modules-"))
        loaded: list[str] = []
        for module in installed:
            package = package_path(modules_dir, module.file)
            try:
                actual = sha256_file(package)
            except OSError:
                ACTIVATION.errors[module.id] = "missing"
                log.error("modules: the package of “%s” is missing", module.id)
                continue
            if actual != module.sha256:
                ACTIVATION.errors[module.id] = "checksum"
                log.error(
                    "modules: “%s” not loaded, its package changed (expected %s, found %s)",
                    module.id,
                    module.sha256,
                    actual,
                )
                continue
            try:
                with zipfile.ZipFile(package) as archive:
                    manifest = json.loads(archive.read("trameo-module.json"))
                wheels = [str(w) for w in (manifest.get("server") or {}).get("wheels", [])]
                target = runtime / module.id
                target.mkdir()
                _unpack_wheels(package, wheels, target, limit_mb)
            except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
                ACTIVATION.errors[module.id] = "unreadable"
                log.error("modules: “%s” could not be unpacked: %s", module.id, exc)
                continue
            if wheels:
                # Appended: a module never hides Trameo's own packages.
                sys.path.append(str(target))
            loaded.append(module.id)
            log.info("modules: “%s” %s ready", module.id, module.version)
        ACTIVATION.loaded = tuple(loaded)
        return ACTIVATION


def _signature(modules_dir: Path) -> tuple[int, int] | None:
    try:
        info = (modules_dir / STATE_FILE).stat()
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size)


def watch_state(modules_dir: Path, *, interval: float = 3.0) -> threading.Thread:
    """Stops the process (SIGTERM) when `state.json` changes; Docker starts it again with the
    new modules."""
    first = _signature(modules_dir)

    def run() -> None:
        stop = threading.Event()
        while not stop.wait(interval):
            if _signature(modules_dir) != first:
                log.warning("modules: the installed modules changed, restarting")
                os.kill(os.getpid(), signal.SIGTERM)
                return

    thread = threading.Thread(target=run, name="trameo-modules-watch", daemon=True)
    thread.start()
    return thread
