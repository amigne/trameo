# The module API

Extension modules add blocks, marks, and automation triggers, conditions and actions to Trameo. A module runs like a native module: in the browser and on the server. This guide describes the **versioned API** a module is written against (#226). [ADR 0048](adr/0048-module-api.md) explains the choices; [ADR 0005](adr/0005-modules-de-blocs.md) the blocks themselves; [`docs/modules.md`](modules.md) (French) walks through writing a block.

The reference module is [`extensions/progress`](../extensions/progress): a progress bar block that only uses the API.

## Two packages, one version

| Side   | Package              | Import                                                    |
| ------ | -------------------- | --------------------------------------------------------- |
| Client | `@trameo/module-api` | `import { defineModule, Node } from "@trameo/module-api"` |
| Server | `trameo_module_api`  | `from trameo_module_api import BlockModule`               |

Both carry the same version, `1.0.0` today (`MODULE_API_VERSION`, `API_VERSION`), and follow semantic versioning:

- a module written for `1.x` keeps working with every later `1.y`;
- a name to be removed is first deprecated for at least one minor version, with a warning, and goes only with the next major version;
- everything else in Trameo (`@trameo/editor`, `trameo.blocks`, `trameo.core`…) may change at any release. A module never imports it.

A module declares the range it was written for, with comparators separated by commas or spaces: `^1.0` (any 1.x from 1.0), `~1.2` (1.2.x), `>=1.0,<2`, `1.0.0`, `*`.

```ts
export default defineModule({
  id: "weather",
  name: "Weather",
  api: "^1.0",
  blocks: [
    /* … */
  ],
});
```

```python
module = BlockModule(id="weather", name="Weather", blocks=(...), api="^1.0")
automations = AutomationModule(id="weather", name="Weather", actions=(...), api="^1.0")
```

Outside its range, Trameo refuses the module with a message naming both versions (in the browser console, the server log and the installer). Its blocks stay in documents as unsupported blocks: shown as such, kept intact, never rewritten.

## What the client API gives

- the contract: `defineModule`, `TrameoModule`, `BlockDefinition`, `MarkDefinition`, `SlashItem`, `ToolbarItem`, `MarkdownContext`, `BlockNode`, the automation types (`AutomationAction`, `AutomationLocalContext`…);
- attached files (ADR 0008): `fileHostOf(editor)`, `useFile(editor, fileId)`, `exportPath(fileId, name)`;
- translations: `msg` to mark English texts, `useT(moduleId)` in components; the module's catalogs go in `messages`;
- **shared libraries**: the TipTap pieces a block needs (`Node`, `Mark`, `Extension`, `mergeAttributes`, input rules, `NodeViewWrapper`, `NodeViewContent`, `ReactNodeViewRenderer`, `NodeViewProps`). Trameo provides them, so a module uses the editor's own instances; React is provided too. A module never bundles TipTap, ProseMirror or React.

A block receives what it needs through its contexts: the editor in its node view and commands, `MarkdownContext` for conversions, `AutomationLocalContext` for an automation step run on the device.

## What the server API gives

- blocks: `BlockModule`, `BlockConverter`, `MarkConverter`, `MarkdownContext`, `Node`, declared through the `trameo.blocks` entry point group; `FILE_ATTR` and `export_path` for blocks holding an attached file;
- automations: `AutomationModule`, `Trigger`, `Condition`, `Action`, `Setting`, `StepError`, `Event`, declared through the `trameo.automations` group. Ids start with `x.<module id>.`;
- the **step context**: a module's action or condition receives a `StepContext`, never the automation service. It holds the ids of the run (`run_id`, `automation_id`, `workspace_id`, `acting_id`, `triggered_by`), `now`, the read-only `variables`, and:
  - `require_page(page_id, action)` and `require_workspace(action)`: a permanent failure when the acting account may not;
  - `write(doc_id, update)`: a Yjs update applied as the acting account (history, rights);
  - `notify(events)`;
  - `http()`: an HTTP client limited to the addresses automations may reach (`TRAMEO_AUTOMATION_ALLOWED_NETWORKS`), never the server's own network;
  - `log`: a logger named after the module.

The context is the only door: a module that keeps to it can later run its server side in a separate process limited to its permissions (#244) without changing.

## The manifest

Each module has a `trameo-module.json` at its root. The installer (#108) shows it to the administrator before anything runs.

```json
{
  "id": "progress",
  "name": "Progress bar (example)",
  "version": "0.1.0",
  "author": "Trameo",
  "source": "https://github.com/amigne/trameo/tree/master/extensions/progress",
  "license": "BSD-3-Clause",
  "description": "A progress bar block: the reference external module.",
  "api": "^1.0",
  "client": "dist/index.js",
  "server": {
    "wheels": ["python/dist/trameo_block_progress-0.1.0-py3-none-any.whl"],
    "blocks": "trameo_block_progress:module"
  },
  "contributes": { "blocks": ["progressBar"] },
  "permissions": [],
  "translations": ["en", "fr"]
}
```

| Field          | Rule                                                                                                 |
| -------------- | ---------------------------------------------------------------------------------------------------- |
| `id`           | lowercase letters, digits and hyphens (2–40), not `core`, `trameo` or `x`                            |
| `version`      | semantic version (`1.2.3`)                                                                           |
| `source`       | an `https://` address                                                                                |
| `api`          | the supported range of the module API                                                                |
| `client`       | the built ES module, relative to the module's folder                                                 |
| `server`       | the bundled wheels, and the `blocks` and `automations` entry points they declare                     |
| `contributes`  | block and mark types; automation `triggers`, `conditions` and `actions`, ids starting `x.<id>.`      |
| `permissions`  | among `network`, `files`, `notifications`, `pages`, `workspaces`, `secrets`; shown, not enforced yet |
| `translations` | language codes of the module's catalogs                                                              |

A module has a client side, a server side, or both. Paths never leave the module's folder. The same rules are checked on both sides, on the shared cases of [`fixtures/modules/cases.json`](../fixtures/modules/cases.json).

## Imports of the core

The installer warns about any import of Trameo outside the API: `trameo.*` in Python (except `trameo_module_api`), `@trameo/*` in JavaScript (except `@trameo/module-api`). Type declarations (`.d.ts`) are not checked. The reference module passes the check (`server/tests/test_module_api.py`).

## Building a module

The reference module shows the build:

```bash
pnpm --filter trameo-block-progress package
```

- the client: `vite build` in library mode, one ES module `dist/index.js`, with React and `@trameo/module-api` left external (`vite.config.ts`);
- the server: `uv build --wheel`, a wheel whose `pyproject.toml` declares the entry points.

Until the installer (#108) loads modules at runtime, a module is still installed at build time, as `docs/modules.md` describes.
