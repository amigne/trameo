"""Shared libraries of a module's client code (#108, ADR 0050).

A module's client bundle leaves React and the module API external: it imports them by
their bare names (`import { jsx } from "react/jsx-runtime"`). A browser resolves no bare
name without an import map, which the strict CSP rules out (it would be an inline script).
So Trameo serves the bundle with those imports turned into reads of the instances the
application exposes (`globalThis.__trameoShared`, set before modules load):

    import{jsx as e}from"react/jsx-runtime"  →  const{jsx:e}=__trameoShared["react/jsx-runtime"];

Only static imports of the shared names are rewritten. Relative imports (other files of the
module) stay. Any other bare import, a re-export of a shared name or a dynamic import of
one is refused at install: the module must bundle its own dependencies.
"""

import json
import re

SHARED = ("react", "react/jsx-runtime", "react-dom", "@trameo/module-api")
GLOBAL = "globalThis.__trameoShared"

_STRING = r"""(?:"([^"\n]*)"|'([^'\n]*)')"""
_IMPORT_FROM = re.compile(r"\bimport\s*([\w$*{][^;'\"]*?)\s*from\s*" + _STRING + r"\s*;?")
_IMPORT_BARE = re.compile(r"\bimport\s*" + _STRING + r"\s*;?")
_EXPORT_FROM = re.compile(r"\bexport\s*(?:\*|\{[^}]*\})\s*(?:as\s+[\w$]+\s*)?from\s*" + _STRING)
_DYNAMIC = re.compile(r"\bimport\s*\(\s*" + _STRING + r"\s*\)")
_IDENT = re.compile(r"^[\w$]+$")


class SharedImportError(ValueError):
    pass


def _specifier(match: re.Match[str], first: int) -> str:
    return match.group(first) if match.group(first) is not None else match.group(first + 1)


def _relative(name: str) -> bool:
    return name.startswith(("./", "../"))


def _bindings(clause: str, source: str) -> str:
    """The declarations of an import clause (`a`, `* as a`, `{a as b, c}`, `a, {b}`)."""
    access = f"{GLOBAL}[{json.dumps(source)}]"
    parts: list[str] = []
    rest = clause.strip()
    default, _, after = rest.partition(",") if not rest.startswith(("{", "*")) else ("", "", rest)
    default = default.strip()
    if default:
        if not _IDENT.match(default):
            raise SharedImportError(f"unexpected import of “{source}”: {clause}")
        parts.append(f"const {default}=({access}).default??{access};")
    after = after.strip()
    if after.startswith("*"):
        name = after[1:].strip()
        if not name.startswith("as") or not _IDENT.match(name[2:].strip()):
            raise SharedImportError(f"unexpected import of “{source}”: {clause}")
        parts.append(f"const {name[2:].strip()}={access};")
    elif after.startswith("{"):
        if not after.endswith("}"):
            raise SharedImportError(f"unexpected import of “{source}”: {clause}")
        names: list[str] = []
        for item in after[1:-1].split(","):
            item = item.strip()
            if not item:
                continue
            original, _, alias = (part.strip() for part in item.partition(" as "))
            if not _IDENT.match(original) or (alias and not _IDENT.match(alias)):
                raise SharedImportError(f"unexpected import of “{source}”: {clause}")
            names.append(f"{original}:{alias}" if alias else original)
        parts.append(f"const{{{','.join(names)}}}={access};")
    elif after:
        raise SharedImportError(f"unexpected import of “{source}”: {clause}")
    return "".join(parts)


def rewrite(code: str) -> str:
    """The client code with its shared imports read from the application's instances."""

    def from_clause(match: re.Match[str]) -> str:
        source = _specifier(match, 2)
        if _relative(source):
            return match.group(0)
        if source not in SHARED:
            raise SharedImportError(f"imports “{source}”, which is neither shared nor bundled")
        return _bindings(match.group(1), source)

    def bare(match: re.Match[str]) -> str:
        source = _specifier(match, 1)
        if _relative(source):
            return match.group(0)
        if source in SHARED:
            return ""  # the application has already loaded it
        raise SharedImportError(f"imports “{source}”, which is neither shared nor bundled")

    for pattern, what in ((_EXPORT_FROM, "re-exports"), (_DYNAMIC, "loads")):
        for match in pattern.finditer(code):
            source = _specifier(match, 1)
            if not _relative(source):
                raise SharedImportError(f"{what} “{source}”: only relative files may be")
    code = _IMPORT_FROM.sub(from_clause, code)
    return _IMPORT_BARE.sub(bare, code)
