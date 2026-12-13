/**
 * Block registry: gathers the installed modules and checks that they do not step on each
 * other (two modules that declare the same block type, for example).
 */
import { type AnyExtension, getSchema } from "@tiptap/core";
import Document from "@tiptap/extension-document";
import Text from "@tiptap/extension-text";
import { addMessages } from "@trameo/i18n";
import type {
  BlockDefinition,
  BlockNode,
  ContextToolbar,
  MarkDefinition,
  MarkdownOptions,
  SlashItem,
  ToolbarItem,
  TrameoModule,
} from "./contract.ts";
import { ownEntry } from "./entries.ts";
import { MarkdownSerializer } from "./markdown.ts";
import { apiRefusal } from "./module-api-version.ts";
import { type KnownSchema, knownSchema } from "./preserve.ts";

/** Nodes that are not blocks: the root and text. */
const BASE_NODES = new Set(["doc", "text"]);

export class BlockRegistry {
  readonly modules: readonly TrameoModule[];
  /** Why modules were refused (written for another module API). */
  readonly refused: readonly string[];
  readonly blocks: ReadonlyMap<string, BlockDefinition>;
  readonly marks: ReadonlyMap<string, MarkDefinition>;
  readonly slashItems: readonly SlashItem[];
  readonly toolbarItems: readonly ToolbarItem[];
  /** Contextual toolbars, by block type. */
  readonly contextToolbars: ReadonlyMap<string, ContextToolbar>;
  /** TipTap extensions of all modules, root and text included. */
  readonly extensions: readonly AnyExtension[];
  readonly known: KnownSchema;
  readonly #markdown: MarkdownSerializer;

  constructor(installed: readonly TrameoModule[]) {
    const refused: string[] = [];
    const modules = installed.filter((module) => {
      const why = apiRefusal(module.id, module.api);
      if (why) {
        refused.push(why);
        console.error(`Block module refused: ${why}`);
      }
      return why === null;
    });
    this.refused = refused;
    const blocks = new Map<string, BlockDefinition>();
    const marks = new Map<string, MarkDefinition>();
    const owners = new Map<string, string>();
    const claim = (kind: string, type: string, module: TrameoModule) => {
      const owner = owners.get(type);
      if (owner !== undefined || BASE_NODES.has(type)) {
        throw new Error(
          `The ${kind} "${type}" of module "${module.id}" is already declared by "${owner ?? "trameo"}".`,
        );
      }
      owners.set(type, module.id);
    };
    const ids = new Set<string>();
    for (const module of modules) {
      if (ids.has(module.id)) throw new Error(`Module "${module.id}" loaded twice.`);
      ids.add(module.id);
      if (module.messages) addMessages(module.id, module.messages);
      for (const block of module.blocks ?? []) {
        claim("block", block.type, module);
        blocks.set(block.type, block);
        for (const item of block.slash ?? []) ownEntry(item, module.id);
        if (block.contextToolbar) {
          ownEntry(block.contextToolbar, module.id);
          for (const item of block.contextToolbar.items) ownEntry(item, module.id);
        }
      }
      for (const mark of module.marks ?? []) {
        claim("mark", mark.type, module);
        marks.set(mark.type, mark);
        if (mark.toolbar) ownEntry(mark.toolbar, module.id);
      }
      for (const item of module.toolbar ?? []) ownEntry(item, module.id);
    }
    this.modules = modules;
    this.blocks = blocks;
    this.marks = marks;
    this.slashItems = [...blocks.values()].flatMap((b) => b.slash ?? []);
    checkCommands(this.slashItems);
    this.toolbarItems = [
      ...[...marks.values()].flatMap((m) => (m.toolbar ? [m.toolbar] : [])),
      ...modules.flatMap((m) => m.toolbar ?? []),
    ];
    this.contextToolbars = new Map(
      [...blocks.values()].flatMap((b) =>
        b.contextToolbar ? [[b.type, b.contextToolbar] as const] : [],
      ),
    );
    this.extensions = [
      Document,
      Text,
      ...[...blocks.values()].flatMap((b) => b.extensions),
      ...[...marks.values()].flatMap((m) => m.extensions),
      ...modules.flatMap((m) => m.extensions ?? []),
    ];
    this.known = knownSchema(getSchema([...this.extensions]));
    this.#markdown = new MarkdownSerializer(blocks, marks);
  }

  /** Whole page as Markdown (same result as the server's export). */
  toMarkdown(doc: BlockNode, options?: MarkdownOptions): string {
    return this.#markdown.document(doc, options);
  }

  /** Plain text of the page, for search. */
  plainText(doc: BlockNode): string {
    return this.#markdown.documentText(doc);
  }
}

const COMMAND = /^[a-z][a-z0-9-]*$/;

/** Slash commands must be well-formed and unique: "/tabs" has to mean one thing. */
function checkCommands(items: readonly SlashItem[]): void {
  const seen = new Map<string, string>();
  for (const item of items) {
    if (!COMMAND.test(item.command)) {
      throw new Error(`Slash item "${item.id}" has an invalid command "${item.command}".`);
    }
    const other = seen.get(item.command);
    if (other !== undefined) {
      throw new Error(`Slash command "/${item.command}" is used by "${other}" and "${item.id}".`);
    }
    seen.set(item.command, item.id);
  }
}
