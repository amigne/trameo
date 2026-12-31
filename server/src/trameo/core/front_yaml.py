"""How the values without quotes of a front matter are read (#1219): the rules of YAML 1.2,
as Obsidian and most tools do. PyYAML reads YAML 1.1, where `NO` is a box, `12:30` is 750 and
`01234` is 668. The import reads with these rules, and the export puts quotes around the texts
they would read as something else (#1240).
"""

import re
from typing import Any

_RULES: tuple[tuple[str, str, list[str]], ...] = (
    ("null", r"~|null|Null|NULL|", ["~", "n", "N", ""]),
    ("bool", r"true|True|TRUE|false|False|FALSE", list("tTfF")),
    ("int", r"[-+]?(?:0|[1-9][0-9]*)", list("-+0123456789")),
    (
        "float",
        r"[-+]?(?:(?:0|[1-9][0-9]*)\.[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?"
        r"|[-+]?\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN)",
        list("-+0123456789."),
    ),
    (
        "timestamp",
        r"\d{4}-\d\d-\d\d"
        r"(?:(?:[Tt]|[ \t]+)\d\d?:\d\d:\d\d(?:\.\d*)?(?:[ \t]*(?:Z|[-+]\d\d?(?::\d\d)?))?)?",
        list("0123456789"),
    ),
)


def add_rules(target: Any) -> None:
    """Adds these rules to a loader or a dumper of PyYAML."""
    for tag, pattern, first in _RULES:
        target.add_implicit_resolver(
            f"tag:yaml.org,2002:{tag}", re.compile(rf"(?:{pattern})\Z"), first
        )


__all__ = ["add_rules"]
