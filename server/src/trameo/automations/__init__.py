"""Automations (ADR 0038): definitions, catalogs of triggers, conditions and actions, runs
and their guards."""

from trameo.automations.catalog import COMPARE, MANUAL, NOTIFY, compare, core_registry
from trameo.automations.registry import (
    Action,
    Condition,
    DefinitionError,
    Registry,
    Setting,
    StepError,
    Trigger,
)
from trameo.automations.service import (
    FAILED,
    SUSPENDED,
    AutomationInfo,
    AutomationService,
    Context,
    Draft,
    Limits,
    NotFound,
    Refused,
    Rights,
    RunInfo,
    Writer,
    purge_runs,
    without_secrets,
)

__all__ = [
    "COMPARE",
    "FAILED",
    "MANUAL",
    "NOTIFY",
    "SUSPENDED",
    "Action",
    "AutomationInfo",
    "AutomationService",
    "Condition",
    "Context",
    "DefinitionError",
    "Draft",
    "Limits",
    "NotFound",
    "Refused",
    "Registry",
    "Rights",
    "RunInfo",
    "Setting",
    "StepError",
    "Trigger",
    "Writer",
    "compare",
    "core_registry",
    "purge_runs",
    "without_secrets",
]
