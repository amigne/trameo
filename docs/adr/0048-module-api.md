# ADR 0048 — A versioned module API

- **Status**: accepted
- **Date**: 2026-12-13
- Implements [amigne/trameo#226](https://github.com/amigne/trameo/issues/226). Builds on [ADR 0005](0005-modules-de-blocs.md) (block modules) and [ADR 0044](0044-automations.md) (automation modules); prepares the installer of [amigne/trameo#108](https://github.com/amigne/trameo/issues/108).

## Context

A module was compiled with Trameo: it imported `@trameo/editor` and `trameo.blocks`, bundled TipTap, and nothing said which Trameo versions it worked with. A module built outside the repository, installed at runtime (#108), needs a promise that holds across releases, and must not reach into the core.

## Decision

1. **Two facade packages, one version.** `@trameo/module-api` (client) and `trameo_module_api` (server, shipped in the server's distribution) re-export what a module may use, and only that. They share one semantic version (`1.0.0`). The rest of Trameo stays free to change. Deprecation: at least one minor version with a warning before removal at the next major.
2. **Ranges, refused outside.** A module declares `api` (`^1.0`) on its `TrameoModule`, `BlockModule`, `AutomationModule` and manifest. The block registries (client and server) and the automation catalogs refuse a module outside the range, with a message naming both versions; its blocks stay preserved as unsupported (ADR 0005). A module without a range (built with Trameo) is accepted. The range syntax and checks are the same on both sides, tested on shared cases.
3. **A narrow context on the server.** A module's automation actions and conditions get a `StepContext` (ids, rights checks, writing as the acting account, notifying, an HTTP client behind the automations' address guard, a logger), not the service. The core's own entries keep the full `Context`. Block converters already only get a `MarkdownContext`. This keeps the door narrow enough to move the server side of modules into a separate process later (#244).
4. **Shared libraries come from Trameo.** The client API re-exports the TipTap pieces blocks need; React and the API are external in a module's build. A runtime module thus uses the editor's own instances (one ProseMirror schema, one React).
5. **A manifest, `trameo-module.json`**: identity, source, license, API range, client entry, wheels and entry points, contributions, declared permissions (informative for now), translations. Parsed by the same rules on both sides (`trameo.core.modules`, `@trameo/module-api`), so that the installer can check it before running anything.
6. **Imports outside the API are found**, not forbidden: `trameo.core.modules.core_imports` lists imports of Trameo's code in a module's Python and JavaScript files, for the installer's warning.
7. **The example module is the reference**: `extensions/progress` imports only the API, has a manifest and builds to a standalone ES module and a wheel. It stays in the build until the installer loads modules at runtime.

## Consequences

- The version checks live in the core (`trameo.core.modules`, `@trameo/editor`) so that the registries can use them without importing the facades; the facades only re-export.
- Changing a re-exported name is an API change: it needs a deprecation, then a major version.
- Permissions are declared and shown, not enforced, until modules run isolated.
