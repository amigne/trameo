"""Module API (#226, ADR 0048): versions, manifest, imports, refusal, the step context."""

import json
from pathlib import Path
from typing import Any

import pytest

import trameo_module_api as api
from trameo.automations.registry import (
    Action,
    AutomationModule,
    ModuleRefused,
    Registry,
    add_modules,
    check_module,
)
from trameo.blocks import registry as blocks_registry
from trameo.core.modules import (
    ManifestError,
    RangeError,
    core_imports,
    parse_manifest,
    read_manifest,
    refusal,
    supports,
)

CASES = json.loads(
    (Path(__file__).parents[2] / "fixtures" / "modules" / "cases.json").read_text("utf-8")
)
PROGRESS = Path(__file__).parents[2] / "extensions" / "progress"


@pytest.mark.parametrize("case", CASES["manifests"], ids=lambda c: c["name"])
def test_manifest_cases(case: dict[str, Any]) -> None:
    if case["error"] is None:
        assert parse_manifest(case["manifest"]).id
        return
    with pytest.raises(ManifestError) as caught:
        parse_manifest(case["manifest"])
    assert caught.value.where == case["error"]


@pytest.mark.parametrize("case", CASES["ranges"], ids=lambda c: f"{c['range']}@{c['version']}")
def test_range_cases(case: dict[str, Any]) -> None:
    if case["ok"] is None:
        with pytest.raises(RangeError):
            supports(case["range"], case["version"])
    else:
        assert supports(case["range"], case["version"]) is case["ok"]


def test_reference_module() -> None:
    """The example module follows its own rules: a manifest, no import of the core."""
    manifest = read_manifest(PROGRESS)
    assert manifest.id == "progress"
    assert supports(manifest.api)
    assert core_imports(PROGRESS) == []


def test_core_imports_are_found(tmp_path: Path) -> None:
    (tmp_path / "server.py").write_text(
        "import trameo_module_api\nfrom trameo.db import engine\nimport trameo.core.config\n"
    )
    (tmp_path / "client.ts").write_text(
        'import { x } from "@trameo/module-api";\n'
        'import { y } from "@trameo/editor";\n'
        'export * from "@trameo/workspace";\n'
        'const z = await import("@trameo/sync");\n'
    )
    (tmp_path / "types.d.ts").write_text('import type { A } from "@trameo/editor";\n')
    assert core_imports(tmp_path) == [
        "client.ts: @trameo/editor",
        "client.ts: @trameo/workspace",
        "client.ts: @trameo/sync",
        "server.py: trameo.db",
        "server.py: trameo.core.config",
    ]


def test_modules_outside_the_range_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    assert refusal("old", "") is None
    assert refusal("ok", "^1.0") is None
    assert "needs the module API ^2.0" in (refusal("next", "^2.0") or "")

    async def run(context: Any, config: dict[str, Any]) -> None:
        return None

    later = AutomationModule(
        "later", "Later", actions=(Action("x.later.go", "Go", run=run),), api="^2.0"
    )
    with pytest.raises(ModuleRefused, match="module API"):
        check_module(Registry(), later)
    registry = Registry()
    assert add_modules(registry, [later])
    assert "x.later.go" not in registry.actions

    class Entry:
        name = "later"

        @staticmethod
        def load() -> api.BlockModule:
            return api.BlockModule("later", "Later", api="^2.0")

    monkeypatch.setattr(blocks_registry, "entry_points", lambda group: [Entry()])
    assert [m.id for m in blocks_registry.installed_modules()] == ["core"]


def test_step_context_is_narrow() -> None:
    """A module gets the ids, rights checks, writing, notifying and a guarded network,
    never the service."""
    public = {name for name in dir(api.StepContext) if not name.startswith("_")}
    assert public == {
        "acting_id",
        "automation_id",
        "http",
        "log",
        "module_id",
        "notify",
        "now",
        "require_page",
        "require_workspace",
        "run_id",
        "triggered_by",
        "variables",
        "workspace_id",
        "write",
    }
