"""Extension modules: API version, manifest, imports outside the API (#226, ADR 0048).

The public face for modules is `trameo_module_api`; this package holds what the core
itself needs to check them, without depending on any business module.
"""

from trameo.core.modules.imports import (
    CLIENT_API,
    JS_SUFFIXES,
    LOADED_JS,
    SERVER_API,
    core_imports,
)
from trameo.core.modules.manifest import (
    MANIFEST_FILE,
    PERMISSIONS,
    Contributions,
    Manifest,
    ManifestError,
    parse_manifest,
    read_manifest,
)
from trameo.core.modules.version import API_VERSION, RangeError, check_range, supports

__all__ = [
    "API_VERSION",
    "CLIENT_API",
    "JS_SUFFIXES",
    "LOADED_JS",
    "MANIFEST_FILE",
    "PERMISSIONS",
    "SERVER_API",
    "Contributions",
    "Manifest",
    "ManifestError",
    "RangeError",
    "check_range",
    "core_imports",
    "parse_manifest",
    "read_manifest",
    "refusal",
    "supports",
]


def refusal(module_id: str, api: str) -> str | None:
    """Why a module declaring the API range `api` is refused, or None. A module that
    declares no range is accepted (modules built with Trameo itself)."""
    if not api:
        return None
    try:
        if supports(api):
            return None
    except RangeError as exc:
        return f"module “{module_id}”: {exc}"
    return f"module “{module_id}” needs the module API {api}; this Trameo provides {API_VERSION}"
