# Writing a block module

A module adds blocks to the Trameo editor. The core blocks (`packages/blocks-core`) are a module themselves: anything they do, a third-party module can do. The full example is in [`extensions/progress`](../extensions/progress), a "progress bar" block. [ADR 0005](adr/0005-block-modules.md) explains the design choices.

A module has two parts:

| Part   | Package                             | Role                                                                 |
| ------ | ----------------------------------- | -------------------------------------------------------------------- |
| Web    | npm, exports a `TrameoModule`       | The block in the editor: TipTap node, React view, "/" menu, Markdown |
| Server | Python, `trameo.blocks` entry point | Markdown export and text for search, without a browser               |

The server part is optional. Without it, the export of a page takes the text of the block, or its attributes in an HTML comment.

A module imports only the module API, `@trameo/module-api` on the web side and `trameo_module_api` on the server side. It declares the range of versions it supports (`api: "^1.0"`) and a `trameo-module.json` manifest. See [the module API](module-api.md) and [ADR 0048](adr/0048-module-api.md).

## 1. The block in the editor

```tsx
import { defineModule, Node } from "@trameo/module-api";

const Sensor = Node.create({
  name: "haSensor", // prefixed with the module name, and stored in documents
  group: "block",
  atom: true,
  addAttributes: () => ({ entity: { default: "" } }),
  parseHTML: () => [{ tag: "div[data-ha-sensor]" }],
  renderHTML: ({ HTMLAttributes }) => ["div", { "data-ha-sensor": "", ...HTMLAttributes }],
  // addNodeView: () => ReactNodeViewRenderer(SensorView),
});

export default defineModule({
  id: "ha",
  name: "Home Assistant",
  api: "^1.0",
  blocks: [
    {
      type: "haSensor",
      version: 1,
      extensions: [Sensor],
      slash: [
        {
          id: "ha-sensor",
          command: "ha-sensor",
          title: "Sensor",
          keywords: ["home automation", "sensor"],
          group: "Modules",
          run: (editor, range) =>
            editor.chain().focus().deleteRange(range).insertContent({ type: "haSensor" }).run(),
        },
      ],
      toMarkdown: (node, ctx) => `Sensor ${ctx.escape(String(node.attrs?.entity ?? ""))}`,
      plainText: (node) => String(node.attrs?.entity ?? ""),
    },
  ],
});
```

Rules to follow:

- **The type is final.** It is stored in every page that contains the block. Prefix it with the module id, in camelCase, without a hyphen.
- **So are the attributes.** To evolve a block, add attributes with a default value, and increase `version`. To rename or transform an attribute, declare a migration (`migrations`, on both sides): see [Block migrations](module-api.md#block-migrations) and [ADR 0049](adr/0049-block-migrations.md).
- **The conversion works on the ProseMirror JSON** (`BlockNode`), not on the editor: it must stay pure. `ctx` provides `blocks`, `inline`, `text`, `indent` and `escape`, with the same rules as the server.
- Two modules cannot declare the same type: the registry refuses to start and names both modules.
- **Each "/" menu entry has an English command** (`command`), the same whatever the interface language: lowercase letters, digits and hyphens, unique across all modules (otherwise the registry refuses it). It ranks before the title in the search and is shown on the right of the entry. Prefix it with the module id.
- **A block's interface.** Besides the "/" menu, a block can declare a toolbar shown while the cursor is inside it (`contextToolbar`, like the table's), and a button of the formatting toolbar can open a panel (`panel`, like the color picker). A module can also add buttons to this toolbar without a mark (`toolbar`, like alignment).
- **What is not shared is not written.** A display state (block collapsed, tab selected) stays in the view: writing it into the page would change it for everyone, and a reader could not.
- **Colors by name** (`red`, `blue`…, see `COLORS` in `@trameo/blocks-core`), not by value: the theme chooses the shade.
- **Notes and links in the export.** `ctx.footnote(text)` returns the note reference (`[^1]`) and adds its definition at the end of the page; `ctx.pageTitle(id)` gives the current title of a page of the workspace, or null. On the server side: `ctx.footnote` and `ctx.page_title`. `ctx.root` gives the whole document being converted, as the table of contents does (same name on both sides).
- **A link to a page** goes through `pageHostOf(editor)` (search, opening) and `usePage(editor, id)` (current title), without knowing the tree or the routing.
- **A block that attaches a file** stores it in an attribute named `fileId` ([ADR 0008](adr/0008-attached-files.md)). The server reads this attribute for read permissions, cleanup and the zip export, without knowing anything about the block. In the view, `fileHostOf(editor)` gives the file host (`add` to upload a `File`, `canUpload`), and `useFile(editor, fileId)` gives the address to display and the upload state. In the export, `exportPath(fileId, name)` gives the path of the file in the zip; `export_path` from `trameo_module_api` does the same on the server side.

## 2. The server-side conversion

```python
from trameo_module_api import BlockConverter, BlockModule, MarkdownContext, Node


def to_markdown(node: Node, ctx: MarkdownContext) -> str:
    return f"Sensor {ctx.escape(str((node.get('attrs') or {}).get('entity', '')))}"


module = BlockModule(
    id="ha",
    name="Home Assistant",
    blocks=(BlockConverter("haSensor", to_markdown),),
)
```

```toml
# pyproject.toml of the package
[project.entry-points."trameo.blocks"]
ha = "trameo_block_ha:module"
```

Numbers read from Yjs are normalized as in JavaScript (`1.0` becomes `1`), so that both conversions give the same text.

## 3. Shared cases

Add a file in `fixtures/blocks/` with `"modules": ["ha"]`, a document, and the expected Markdown and text. The client tests (`apps/web/src/modules.test.ts`) and the server tests (`server/tests/test_blocks.py`) both check it, once the module is installed.

## 4. Installing the module

A module is installed from the interface, without rebuilding the images ([ADR 0050](adr/0050-module-installer.md)):

1. build the client and the wheel (`pnpm --filter trameo-block-progress package` for the example module);
2. make a package of them: `cd server && uv run trameo module pack ../extensions/progress`;
3. sign it if you distribute it: `uv run trameo module sign <package> --key <key>`;
4. an instance administrator installs it in **Administration › Modules**.

See [Packaging and installing](module-api.md#packaging-and-installing) for the checks made at install and at startup.

A module can still be built into the image: add it to the dependencies and to the `builtIn` list of `apps/web/src/modules.ts`, and to the `modules` group of `server/pyproject.toml`, then rebuild the images.

## What happens without the module

A device that does not have the module shows the block as "not supported here" and keeps it intact: it is neither changed nor erased, even when the rest of the page is edited (see `packages/editor/src/preserve.ts`). It can be moved or deleted as a whole block.

A module runs with the same rights as Trameo: install only modules whose code you read or trust.
