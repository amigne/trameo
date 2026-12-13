"""Catalogs of triggers, conditions and actions, and the checks of definitions (ADR 0044).

An entry declares its settings, its outputs and where it runs. Its server function
receives a `Context`. Trameo's own entries are in `catalog.py`. An installed module adds
its own (#226) through an entry point of the `trameo.automations` group pointing to an
`AutomationModule`:

    [project.entry-points."trameo.automations"]
    progress = "trameo_block_progress:automations"

The ids of a module's entries start with `x.` (`x.progress.set`); a module that breaks
this rule, or reuses an id already declared, is refused as a whole.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

from trameo.core.modules import refusal

if TYPE_CHECKING:
    from trameo.automations.service import Context

Where = Literal["local", "server", "both"]
SettingKind = Literal["text", "number", "boolean", "choice", "members", "page", "property", "any"]

# Steps nested in branches and handlers, at most.
MAX_NESTING = 10
MAX_STEPS = 200
SECRET = {"secret": True}
ENTRY_POINT_GROUP = "trameo.automations"
EXTERNAL_PREFIX = "x."
CORE = "core"
log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Setting:
    name: str
    kind: SettingKind = "text"
    label: str = ""
    required: bool = False
    secret: bool = False
    choices: tuple[str, ...] = ()
    # Text settings may hold {{variables}}, resolved when the step runs.
    variables: bool = True
    # Whether values made on a device (the outputs of a run continued here, #359) may
    # fill it: not for where a request goes or what credentials it carries.
    device_values: bool = True


@dataclass(frozen=True, slots=True)
class Entry:
    id: str
    label: str
    description: str = ""
    settings: tuple[Setting, ...] = ()
    outputs: tuple[str, ...] = ()
    where: Where = "server"
    # The module that declared it: "core" for Trameo's own.
    module: str = CORE


ActionRun = Callable[["Context", dict[str, Any]], Awaitable[Mapping[str, Any] | None]]
ConditionCheck = Callable[["Context", dict[str, Any]], Awaitable[bool]]


TriggerMatch = Callable[[dict[str, Any], Mapping[str, Any]], bool]


@dataclass(frozen=True, slots=True)
class Trigger(Entry):
    # Whether a person is behind a run (manual, button, page change): it acts with their
    # rights. Otherwise (schedule, webhook) with the author's.
    personal: bool = True
    # For triggers fed by events (page changes…): whether an event concerns an automation
    # with these settings. None: every event does.
    matches: TriggerMatch | None = None


@dataclass(frozen=True, slots=True)
class Condition(Entry):
    check: ConditionCheck | None = None


@dataclass(frozen=True, slots=True)
class Action(Entry):
    run: ActionRun | None = None
    # Outputs also written in the run's log (the status of a webhook call…).
    logged: tuple[str, ...] = ()


class StepError(Exception):
    """An action failed. `temporary`: worth retrying (network, a busy service)."""

    def __init__(
        self, message: str, temporary: bool = False, details: Mapping[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.message = message
        self.temporary = temporary
        # Written in the run's log beside the error (the HTTP status of a failed call…).
        self.details = dict(details or {})


class DefinitionError(ValueError):
    """A definition does not pass the checks: `where` says which part (`steps.2.config`)."""

    def __init__(self, where: str, message: str) -> None:
        super().__init__(f"{where}: {message}")
        self.where = where
        self.message = message


@dataclass(slots=True)
class Registry:
    triggers: dict[str, Trigger] = field(default_factory=dict)
    conditions: dict[str, Condition] = field(default_factory=dict)
    actions: dict[str, Action] = field(default_factory=dict)

    def add_trigger(self, entry: Trigger) -> None:
        self._add(self.triggers, entry)

    def add_condition(self, entry: Condition) -> None:
        self._add(self.conditions, entry)

    def add_action(self, entry: Action) -> None:
        self._add(self.actions, entry)

    @staticmethod
    def _add(into: dict[str, Any], entry: Entry) -> None:
        if entry.id in into:
            raise ValueError(f"{entry.id} is already declared")
        into[entry.id] = entry

    # Checks

    def check_trigger(self, trigger: object) -> Trigger:
        if not isinstance(trigger, dict) or not isinstance(trigger.get("type"), str):
            raise DefinitionError("trigger", "a trigger is {type, config}")
        entry = self.triggers.get(trigger["type"])
        if entry is None:
            raise DefinitionError("trigger.type", f"unknown trigger “{trigger['type']}”")
        check_config(entry, trigger.get("config", {}), "trigger.config")
        return entry

    def check_steps(self, steps: object) -> None:
        ids: set[str] = set()
        count = self._steps(steps, "steps", 1, ids)
        if count > MAX_STEPS:
            raise DefinitionError("steps", f"at most {MAX_STEPS} steps")

    def _steps(self, steps: object, where: str, depth: int, ids: set[str]) -> int:
        if depth > MAX_NESTING:
            raise DefinitionError(where, f"steps nested more than {MAX_NESTING} deep")
        if not isinstance(steps, list):
            raise DefinitionError(where, "a list of steps")
        count = 0
        for index, step in enumerate(steps):
            at = f"{where}.{index}"
            if not isinstance(step, dict):
                raise DefinitionError(at, "a step is an object")
            step_id = step.get("id")
            if not isinstance(step_id, str) or not step_id or len(step_id) > 64:
                raise DefinitionError(f"{at}.id", "each step has an id")
            if step_id in ids:
                raise DefinitionError(f"{at}.id", f"the id “{step_id}” is used twice")
            ids.add(step_id)
            count += 1
            kind = step.get("type")
            if kind == "action":
                entry = self.actions.get(str(step.get("action")))
                if entry is None:
                    raise DefinitionError(f"{at}.action", f"unknown action “{step.get('action')}”")
                check_config(entry, step.get("config", {}), f"{at}.config")
                if "catch" in step:
                    count += self._steps(step["catch"], f"{at}.catch", depth + 1, ids)
            elif kind == "if":
                self.check_condition(step.get("condition"), f"{at}.condition")
                count += self._steps(step.get("then", []), f"{at}.then", depth + 1, ids)
                count += self._steps(step.get("else", []), f"{at}.else", depth + 1, ids)
            else:
                raise DefinitionError(f"{at}.type", "a step is an action or an if")
        return count

    def check_condition(self, condition: object, where: str, depth: int = 0) -> None:
        if depth > MAX_NESTING or not isinstance(condition, dict):
            raise DefinitionError(where, "a condition is {type, config}, {all}, {any} or {not}")
        for key in ("all", "any"):
            if key in condition:
                parts = condition[key]
                if not isinstance(parts, list) or not parts:
                    raise DefinitionError(f"{where}.{key}", "a non-empty list of conditions")
                for index, part in enumerate(parts):
                    self.check_condition(part, f"{where}.{key}.{index}", depth + 1)
                return
        if "not" in condition:
            self.check_condition(condition["not"], f"{where}.not", depth + 1)
            return
        entry = self.conditions.get(str(condition.get("type")))
        if entry is None:
            raise DefinitionError(f"{where}.type", f"unknown condition “{condition.get('type')}”")
        check_config(entry, condition.get("config", {}), f"{where}.config")


@dataclass(frozen=True, slots=True)
class AutomationModule:
    """What an installed module adds to the catalogs."""

    id: str
    name: str
    triggers: tuple[Trigger, ...] = ()
    conditions: tuple[Condition, ...] = ()
    actions: tuple[Action, ...] = ()
    # Range of the module API it was written for (`^1.0`, ADR 0048); refused outside it.
    api: str = ""

    def entries(self) -> list[Entry]:
        return [*self.triggers, *self.conditions, *self.actions]


class ModuleRefused(ValueError):
    pass


def check_module(registry: Registry, module: AutomationModule) -> None:
    """Refuses a module written for another module API, or whose entries do not start
    with `x.` or reuse a declared id."""
    refused = refusal(module.id, module.api)
    if refused:
        raise ModuleRefused(refused)
    seen: set[tuple[type, str]] = set()
    for entry in module.entries():
        if not entry.id.startswith(EXTERNAL_PREFIX) or len(entry.id) <= len(EXTERNAL_PREFIX):
            raise ModuleRefused(
                f"module “{module.id}”: “{entry.id}” must start with “{EXTERNAL_PREFIX}”"
            )
        catalog = (
            registry.triggers
            if isinstance(entry, Trigger)
            else registry.conditions
            if isinstance(entry, Condition)
            else registry.actions
        )
        if entry.id in catalog or (type(entry), entry.id) in seen:
            owner = catalog[entry.id].module if entry.id in catalog else module.id
            raise ModuleRefused(
                f"module “{module.id}”: “{entry.id}” is already declared by “{owner}”"
            )
        seen.add((type(entry), entry.id))


def add_modules(registry: Registry, modules: Iterable[AutomationModule]) -> list[str]:
    """Adds the modules' entries; returns why the refused modules were refused."""
    refused: list[str] = []
    for module in modules:
        try:
            check_module(registry, module)
        except ModuleRefused as exc:
            log.error("automation module refused: %s", exc)
            refused.append(str(exc))
            continue
        for trigger in module.triggers:
            registry.add_trigger(replace(trigger, module=module.id))
        for condition in module.conditions:
            registry.add_condition(replace(condition, module=module.id))
        for action in module.actions:
            registry.add_action(replace(action, module=module.id))
        log.info("automation module loaded: %s (%s)", module.id, module.name)
    return refused


def installed_modules() -> list[AutomationModule]:
    """The modules installed in the server's environment, sorted by entry point name."""
    found: list[AutomationModule] = []
    for entry in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        try:
            module = entry.load()
        except Exception:
            log.exception("automation module “%s” could not be loaded", entry.name)
            continue
        if not isinstance(module, AutomationModule):
            log.error("entry point “%s” does not refer to an AutomationModule", entry.name)
            continue
        found.append(module)
    return found


def check_config(entry: Entry, config: object, where: str) -> None:
    if not isinstance(config, dict):
        raise DefinitionError(where, "settings are an object")
    known = {setting.name for setting in entry.settings}
    for name in config:
        if name not in known:
            raise DefinitionError(f"{where}.{name}", "unknown setting")
    for setting in entry.settings:
        value = config.get(setting.name)
        if value is None or value == "":
            if setting.required:
                raise DefinitionError(f"{where}.{setting.name}", "required")
            continue
        if isinstance(value, str) and "{{" in value and setting.variables:
            continue
        if not _fits(setting, value):
            raise DefinitionError(f"{where}.{setting.name}", f"expected {setting.kind}")


def _fits(setting: Setting, value: object) -> bool:
    match setting.kind:
        case "text":
            return isinstance(value, str) or value == SECRET
        case "number":
            return isinstance(value, int | float) and not isinstance(value, bool)
        case "boolean":
            return isinstance(value, bool)
        case "choice":
            return value in setting.choices
        case "members":
            return isinstance(value, list) and all(
                _uuid(v) or v in ("author", "trigger") for v in value
            )
        case "page":
            return _uuid(value)
        case _:
            return True


def _uuid(value: object) -> bool:
    try:
        UUID(str(value))
    except ValueError:
        return False
    return True


def secret_paths(
    registry: Registry, trigger: dict[str, Any], steps: list[Any]
) -> list[tuple[dict[str, Any], str]]:
    """The (config, setting name) pairs that hold secrets, in a checked definition."""
    found: list[tuple[dict[str, Any], str]] = []
    entry = registry.triggers.get(trigger.get("type", ""))
    if entry is not None:
        config = trigger.setdefault("config", {})
        found += [(config, s.name) for s in entry.settings if s.secret]

    def walk(items: list[Any]) -> None:
        for step in items:
            if step.get("type") == "action":
                action = registry.actions.get(step.get("action", ""))
                if action is not None:
                    config = step.setdefault("config", {})
                    found.extend((config, s.name) for s in action.settings if s.secret)
                walk(step.get("catch", []))
            elif step.get("type") == "if":
                walk(step.get("then", []))
                walk(step.get("else", []))

    walk(steps)
    return found
