"""Imports of the core by a module, outside the API (#226, ADR 0048).

A module only talks to Trameo through `trameo_module_api` (server) and `@trameo/module-api`
(client), and through the shared libraries Trameo provides. The installer (#108) warns
about any other import of Trameo's code: such a module may break with the next release,
and could not run isolated later (#244).
"""

import ast
import re
from pathlib import Path

SERVER_API = "trameo_module_api"
CLIENT_API = "@trameo/module-api"
_JS_IMPORT = re.compile(
    r"""(?:\bimport\s*(?:[^'";]*?\bfrom\s*)?|\bexport\s+[^'";]*?\bfrom\s*|\bimport\s*\(\s*|\brequire\s*\(\s*)['"]([^'"]+)['"]"""
)
# Script files read for their imports; a module's client loads only `LOADED_JS` (#570).
JS_SUFFIXES = (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx")
LOADED_JS = (".js", ".mjs")


def _python_imports(path: Path) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except OSError, SyntaxError, ValueError:
        return []
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.append(node.module)
    return names


def core_imports(root: Path) -> list[str]:
    """`file: module` for each import of Trameo's code outside the module API, in the
    Python and JavaScript files under `root`."""
    found: list[str] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or "node_modules" in path.parts:
            continue
        relative = path.relative_to(root).as_posix()
        if path.suffix == ".py":
            for name in _python_imports(path):
                if name == "trameo" or name.startswith("trameo."):
                    found.append(f"{relative}: {name}")
        elif path.suffix in JS_SUFFIXES and not path.name.endswith(".d.ts"):
            # Type declarations never run: TypeScript writes the packages the API's types
            # come from in them.
            try:
                text = path.read_text(encoding="utf-8")
            except OSError, UnicodeDecodeError:
                continue
            for name in _JS_IMPORT.findall(text):
                if name.startswith("@trameo/") and not (
                    name == CLIENT_API or name.startswith(CLIENT_API + "/")
                ):
                    found.append(f"{relative}: {name}")
    return found
