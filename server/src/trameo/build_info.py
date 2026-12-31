"""What identifies this build of Trameo (#151), given to signed-in accounts only (#236).

The Docker image writes it to a JSON file at build time (`TRAMEO_BUILD_FILE`): it has no
.git. Elsewhere, git answers: a release is a commit tagged v<something>.
"""

import json
import logging
import os
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

logger = logging.getLogger(__name__)

# Releases of Trameo, oldest first: (version, day).
RELEASES: tuple[tuple[str, str], ...] = (
    ("0.1.0", "2026-12-07"),
    ("0.1.1", "2026-12-09"),
    ("0.1.2", "2026-12-12"),
    ("0.1.3", "2026-12-12"),
    ("0.2.0", "2026-12-14"),
    ("0.2.1", "2026-12-16"),
    ("0.3.0", "2026-12-20"),
    ("0.3.1", "2026-12-20"),
    ("0.3.5", "2026-12-21"),
    ("0.3.6", "2026-12-22"),
    ("0.4.0", "2026-12-22"),
    ("0.4.1", "2026-12-24"),
    ("0.4.2", "2026-12-25"),
    ("0.4.3", "2026-12-26"),
    ("0.5.0", "2026-12-28"),
    ("0.5.1", "2026-12-30"),
    ("0.6.0", "2026-12-31"),
)


@dataclass(frozen=True)
class BuildInfo:
    # Commit the build comes from (12 characters), empty when unknown.
    commit: str
    # Built from a release tag.
    release: bool
    # ISO date of the build, empty when unknown.
    date: str


def _git(*args: str) -> str | None:
    try:
        result = subprocess.run(  # noqa: S603
            ["git", *args],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
            cwd=Path(__file__).parent,
        )
    except OSError, subprocess.SubprocessError:
        return None
    return result.stdout.strip()


def _from_file(path: Path) -> BuildInfo | None:
    try:
        data = json.loads(path.read_text())
    except OSError, ValueError:
        logger.warning("build information unreadable in %s", path)
        return None
    return BuildInfo(
        commit=str(data.get("commit", ""))[:12],
        release=str(data.get("release", "")).strip().lower() in {"1", "true", "yes"},
        date=str(data.get("date", "")),
    )


@cache
def build_info() -> BuildInfo:
    file = os.environ.get("TRAMEO_BUILD_FILE")
    if file and (info := _from_file(Path(file))) is not None:
        return info
    commit = _git("rev-parse", "HEAD") or ""
    release = _git("describe", "--exact-match", "--tags", "--match", "v*") is not None
    started = datetime.now(UTC).isoformat() if commit else ""
    return BuildInfo(commit=commit[:12], release=release, date=started)
