"""The module API of Trameo's server (#226, ADR 0048): the only door into Trameo for the
server side of an extension module.

A module imports from here, never from `trameo`: what is exported here follows semantic
versioning (`API_VERSION`); the rest of Trameo may change at any release. A module
declares the range it was written for (`api="^1.0"` on its `BlockModule` and
`AutomationModule`, and in its manifest); Trameo refuses it outside that range.

Blocks (ADR 0005): `BlockModule`, `BlockConverter`, `MarkConverter`, `MarkdownContext`,
`Node`, through the `trameo.blocks` entry point group; `FILE_ATTR` and `export_path` for
blocks holding an attached file (ADR 0008).

Automations (ADR 0044): `AutomationModule`, `Trigger`, `Condition`, `Action`, `Setting`,
`StepError`, through the `trameo.automations` group. A module's actions and conditions
receive a `StepContext`.

Deprecation: a name to be removed stays at least one minor version with a warning, and
goes only with the next major version.
"""

from trameo.automations.module_context import StepContext
from trameo.automations.registry import (
    Action,
    AutomationModule,
    Condition,
    Setting,
    StepError,
    Trigger,
)
from trameo.blocks import (
    FILE_ATTR,
    BlockConverter,
    BlockModule,
    HtmlContext,
    MarkConverter,
    MarkdownContext,
    Node,
    export_path,
)
from trameo.blocks.migrations import VERSION_ATTR, Step, stored_version
from trameo.core.modules import API_VERSION, supports
from trameo.core.notify import Event

__all__ = [
    "API_VERSION",
    "FILE_ATTR",
    "VERSION_ATTR",
    "Action",
    "AutomationModule",
    "BlockConverter",
    "BlockModule",
    "Condition",
    "Event",
    "HtmlContext",
    "MarkConverter",
    "MarkdownContext",
    "Node",
    "Setting",
    "Step",
    "StepContext",
    "StepError",
    "Trigger",
    "export_path",
    "stored_version",
    "supports",
]
