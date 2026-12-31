# The module API

Extension modules add blocks, marks, and automation triggers, conditions and actions to Trameo. A module runs like a native module: in the browser and on the server. This guide describes the **versioned API** a module is written against (#226). [ADR 0048](../specs/adr/0048-module-api.md) explains the choices; [ADR 0005](../specs/adr/0005-block-modules.md) the blocks themselves; [`docs/modules.md`](modules.md) walks through writing a block.

The reference module is [`extensions/progress`](../extensions/progress): a progress bar block that only uses the API.

## Two packages, one version

| Side   | Package              | Import                                                    |
| ------ | -------------------- | --------------------------------------------------------- |
| Client | `@trameo/module-api` | `import { defineModule, Node } from "@trameo/module-api"` |
| Server | `trameo_module_api`  | `from trameo_module_api import BlockModule`               |

Both carry the same version, `1.1.0` today (`MODULE_API_VERSION`, `API_VERSION`), and follow semantic versioning:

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
- **shared libraries**: the TipTap pieces a block needs (`Node`, `Mark`, `Extension`, `mergeAttributes`, input rules, `NodeViewWrapper`, `NodeViewContent`, `ReactNodeViewRenderer`, `NodeViewProps`). Trameo provides them, so a module uses the editor's own instances; React is provided too. A module never bundles TipTap, ProseMirror or React. Its `ReactNodeViewRenderer` draws the view inside an error boundary: a view that throws shows a short notice with a way to retry, and the rest of the page stays usable.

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

## Texts of a block

A page can be [translated](../specs/adr/0063-page-translations.md) for its reader. The text inside a block is, without anything to declare. Text kept in **attributes** (a label, a title) must be declared on the server side, since version 1.1:

```python
BlockConverter("progressBar", to_markdown, plain_text, texts=("label",))
```

Declare what a reader reads, never an id, an address or a value that code compares.

## A block in the HTML exports

Pages can be [exported as HTML](../specs/adr/0064-html-export.md), written by the server. A block says how, since version 1.1:

```python
def to_html(node: Node, ctx: HtmlContext) -> str:
    return f"<p>{ctx.escape(node['attrs']['label'])}</p>"

BlockConverter("progressBar", to_markdown, plain_text, to_html=to_html)
```

- Without it, the content of the block is written, else its plain text.
- Every text goes through `ctx.escape`: the files are opened from a disk or put on a web site. They run no script and load nothing: the state of the block must read without either.
- `ctx.blocks(nodes)` and `ctx.inline(node)` write the content of the block, `ctx.page_href(id, anchor)` gives the address of a page in the export.

## Block migrations

A block's `version` is the version of its stored shape. To change that shape (rename an attribute, change a value's unit), increase `version` and declare a step from the previous version, with the same result on both sides:

```ts
{
  type: "progressBar",
  version: 2,
  migrations: { 1: (node) => ({ ...node.attrs, value: clampValue(node.attrs?.value) }) },
}
```

```python
def to_v2(node: Node) -> dict[str, Any]:
    attrs = dict(node.get("attrs") or {})
    return {**attrs, "value": clamp_value(attrs.get("value"))}

BlockConverter("progressBar", to_markdown, plain_text, version=2, migrations={1: to_v2})
```

- `migrations[n]` gets the block at version n and returns its **attributes** at version n+1. The type and the content of a block never change: two devices that migrate the same block at the same time then write the same values.
- A version without a step changed nothing stored (an optional attribute added with a default value). A step outside 1 to `version - 1` makes Trameo refuse the module.
- The version is stored in the block's `blockVersion` attribute (`VERSION_ATTR`), once the block has been migrated or when it is created by a module that declares migrations; without it, a block is version 1 (`storedVersion`, `stored_version`).
- When a page opens, Trameo writes the migrations into it, as one change; blocks that arrive later from an older device are migrated as they arrive. Exports, search and the mirror migrate the blocks they read without writing, so that a page nobody has opened since the update converts as the new version.
- A block newer than the installed module is kept as it is: the editor shows a notice in its place and refuses changes to it (it can be moved or deleted as a whole); the conversions treat it as a block of a missing module.

Test the steps on shared cases: a case of `fixtures/blocks` may give the document after migration (`migrated`), checked on both sides, like `progression-versions.json`.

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

- the client: `vite build` in library mode, one ES module `dist/index.js`, with React, `react/jsx-runtime`, `react-dom` and `@trameo/module-api` left external (`vite.config.ts`); its stylesheet is copied next to it (`dist/progress.css`);
- the server: `uv build --wheel`, a wheel whose `pyproject.toml` declares the entry points.

The client bundle may import only those shared names, and its own files by relative paths: any other dependency is bundled. Trameo serves the bundle with the shared imports turned into the application's instances (`import { jsx } from "react/jsx-runtime"` becomes a read of `globalThis.__trameoShared`), since a browser resolves no bare name without an import map, which the strict CSP rules out. Static imports only: re-exporting or dynamically importing a shared name is refused. Every `.css` file next to the client entry is loaded with the module.

Wheels must fit the server's Python and platform (`py3-none-any` for pure Python, the usual case). They must not contain the `trameo` or `trameo_module_api` packages.

## Packaging and installing

A package is a zip with the manifest at its root and the files it names:

```bash
cd server
uv run trameo module pack ../extensions/progress            # progress-0.1.0.zip
uv run trameo module keygen > signing-key.pem               # once; keep it secret
uv run trameo module sign ../extensions/progress/progress-0.1.0.zip --key signing-key.pem
```

- `pack` writes the manifest, the client entry with the files next to it, and the wheels, with fixed dates: the same files give the same package.
- `sign` adds `trameo-module.sig`, an Ed25519 signature of the content digest: the SHA-256 of the sorted lines `<SHA-256 of the file>  <path>` of every other file. `keygen` prints the private key (PEM) and, on its last line, the public key in base64. An administrator trusts it by adding it to `TRAMEO_MODULES_TRUSTED_KEYS`.

An instance administrator installs the package from **Administration › Modules**, by upload or from an `https://` address. Before anything is stored or run, Trameo checks:

- the paths (no absolute path, `..` or link), the number of files and the expanded size;
- the manifest, the API range, the client entry and the wheels it names;
- each wheel's tags against the server, and the entry points the manifest names in the wheels' `entry_points.txt`;
- the client's imports (above), and the signature if there is one;
- that the module's id, block types and marks are not taken by Trameo or another module.

The administrator then sees the identity, checksum, signature status, declared permissions, and the imports of the core if any, and confirms by typing the module's id.

The package is stored on the modules volume (`TRAMEO_MODULES_DIR`, `/data/modules`). At every start, the server and the worker check its SHA-256 against the one recorded at install, unpack its wheels into a folder of their own, and add it to `sys.path`: the entry points then find the module like the ones built in. A package whose checksum no longer matches is not loaded, and the administration shows why. After each install, update, change or removal, both processes restart by themselves (Docker starts them again). `TRAMEO_MODULES_SAFE_MODE=true` starts them without any extension module.

Devices read the list of modules from `/api/v1/modules`, load the client entries before the application starts, and keep the list for a start without network. A file's address carries the package's checksum and never changes; the native applications keep the files for offline use.

## Rules for a module

- Talk to Trameo only through the module API and the contexts it gives (`StepContext`, `MarkdownContext`, the editor). Never import Trameo's code, read its tables or its settings.
- Write no secret to the logs (`StepContext.log`): the settings marked secret, tokens, personal data.
- Declare in the manifest every permission the module needs. They are shown to the administrator and recorded; they will be enforced once modules run isolated (#244).
- Keep the blocks readable without the module: a conversion that only needs the stored attributes, and migrations for every change of their shape.
