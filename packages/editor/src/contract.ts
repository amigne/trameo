/**
 * Contract of block modules.
 *
 * Trameo's core blocks (`@trameo/blocks-core`) and the blocks added by third-party modules
 * follow exactly this contract: nothing is reserved for "built-in" blocks.
 *
 * A module brings blocks (ProseMirror nodes), marks (bold, link…) and their entries in the
 * interface ("/" menu, formatting bar). Conversion to Markdown and plain text works on the
 * ProseMirror JSON, without an editor: the server does the same in Python
 * (`trameo.blocks`), and the cases of `fixtures/blocks` check that both sides give the same
 * result.
 */
import type { AnyExtension, Editor, Range } from "@tiptap/core";
import type { Catalogs } from "@trameo/i18n";
import type { ComponentType } from "react";

/** A node in ProseMirror's JSON format, as stored in the Yjs document. */
export interface BlockNode {
  readonly type: string;
  readonly attrs?: Readonly<Record<string, unknown>>;
  readonly content?: readonly BlockNode[];
  readonly text?: string;
  readonly marks?: readonly MarkNode[];
}

export interface MarkNode {
  readonly type: string;
  readonly attrs?: Readonly<Record<string, unknown>>;
}

/** Conversion tools given to blocks. The same exist on the server. */
export interface MarkdownContext {
  /** Converted child blocks, separated by an empty line (or by `separator`). */
  blocks(nodes: readonly BlockNode[] | undefined, separator?: string): string;
  /** Inline content of a text block: escaped text and marks. */
  inline(node: BlockNode): string;
  /** Plain text of a node and its descendants. */
  text(node: BlockNode): string;
  /** Prefixes each line: `first` for the first one, `prefix` for the following ones. */
  indent(text: string, prefix: string, first?: string): string;
  /** Escapes the characters that have a meaning in Markdown. */
  escape(text: string): string;
  /**
   * Footnote: returns the reference (`[^1]`) and adds the definition at the end of the
   * document. Notes are numbered in the order the conversion meets them.
   */
  footnote(text: string): string;
  /** Current title of a page of the workspace, if known (null otherwise). */
  pageTitle(id: string): string | null;
  /** Other names of a page (#4), or null when not known. */
  pageAliases(id: string): readonly string[] | null;
  /**
   * What `write` gives for the whole document, computed once however many blocks show it;
   * empty outside a document conversion, or when the conversion has added too much text.
   */
  ofDocument(write: (doc: BlockNode) => string): string;
  /** Whole document being converted (null outside a document conversion). */
  readonly root: BlockNode | null;
}

/** What the conversion of a page may know about its workspace. */
export interface MarkdownOptions {
  /** Current title of a page; without it, links keep their stored title. */
  pageTitle?(id: string): string | null | undefined;
  /** Other names of a page (#4); without it, a link chosen by an alias keeps showing it. */
  pageAliases?(id: string): readonly string[] | null | undefined;
}

export type IconComponent = ComponentType<{ size?: number; strokeWidth?: number }>;

/** Entry of the "/" menu. */
export interface SlashItem {
  readonly id: string;
  /**
   * Stable English command typed after "/" (`tabs`, `h1`, `todo`), the same whatever the
   * interface language. Lowercase letters, digits and hyphens; unique across modules.
   */
  readonly command: string;
  readonly title: string;
  readonly description?: string;
  /** Search keywords, besides the title (ignoring accents). */
  readonly keywords?: readonly string[];
  readonly icon?: IconComponent;
  /** Menu section: "Text", "Lists", "Media"… */
  readonly group?: string;
  /** False: the entry is not offered (file uploads impossible, for example). */
  isAvailable?(editor: Editor): boolean;
  /** Replaces `range` (the typed "/search") with the block. */
  run(editor: Editor, range: Range): void;
}

/** Button of the formatting bar shown on a selection. */
export interface ToolbarItem {
  readonly id: string;
  readonly title: string;
  readonly icon: IconComponent;
  /** Shortcut shown in the tooltip, for example "Mod+B". */
  readonly shortcut?: string;
  isActive(editor: Editor): boolean;
  /** Action of the button. Ignored if `panel` is given. */
  run(editor: Editor): void;
  /** Panel opened by the button, in place of the row (choice of a color…). */
  readonly panel?: ComponentType<ToolbarPanelProps>;
  /** Also offered when whole blocks are selected (block handle), not only on text. */
  readonly blocks?: boolean;
  /** False: the button is not shown for this selection. */
  isAvailable?(editor: Editor): boolean;
}

export interface ToolbarPanelProps {
  editor: Editor;
  /** Closes the panel and goes back to the row of buttons. */
  close(): void;
}

/** Toolbar shown while the caret is in a block of this type (table…). */
export interface ContextToolbar {
  /** Accessible name of the bar, for example "Table". */
  readonly label: string;
  readonly items: readonly ToolbarItem[];
}

export interface BlockDefinition {
  /** Name of the ProseMirror node, stored in documents. Prefix it for a third-party module. */
  readonly type: string;
  /** Version of the block's stored shape (#227). A block newer than this is kept as is. */
  readonly version: number;
  /**
   * `migrations[n]` gives the attributes of a version n block at version n+1. A version
   * without a step changed nothing stored. Steps only change attributes.
   */
  readonly migrations?: Readonly<
    Record<number, (node: BlockNode) => Readonly<Record<string, unknown>>>
  >;
  /** TipTap node and related extensions (shortcuts, input rules…). */
  readonly extensions: readonly AnyExtension[];
  readonly slash?: readonly SlashItem[];
  /** Conversion to Markdown. Without it, the children's content is kept as is. */
  toMarkdown?(node: BlockNode, ctx: MarkdownContext): string;
  /** Plain text for search. Without it, the text of the descendants. */
  plainText?(node: BlockNode, ctx: MarkdownContext): string;
  /** Toolbar when the caret is in this block. */
  readonly contextToolbar?: ContextToolbar;
}

export interface MarkDefinition {
  readonly type: string;
  readonly extensions: readonly AnyExtension[];
  /** Markdown delimiters. Without them, the text is kept without the mark. */
  readonly markdown?: {
    open(attrs: Readonly<Record<string, unknown>>): string;
    close(attrs: Readonly<Record<string, unknown>>): string;
    /** The text inside is not escaped (code). */
    readonly raw?: boolean;
  };
  readonly toolbar?: ToolbarItem;
}

/** A setting of an automation trigger, condition or action (ADR 0044). */
export interface AutomationSetting {
  readonly name: string;
  readonly kind?:
    | "text"
    | "number"
    | "boolean"
    | "choice"
    | "members"
    | "page"
    | "property"
    | "any";
  /** English, marked with `msg`; translated when shown. */
  readonly label?: string;
  readonly required?: boolean;
  /** Stored encrypted on the server and never sent to devices. */
  readonly secret?: boolean;
  readonly choices?: readonly string[];
}

/** What a step gets when it runs on the device (#246). */
export interface AutomationLocalContext {
  readonly workspaceId: string;
  readonly automationId: string;
  readonly runId: string;
  /** The account the run acts for. */
  readonly actingId: string;
  readonly variables: Readonly<Record<string, unknown>>;
  readonly now: Date;
}

/**
 * An entry of the automation catalogs. Ids of modules other than the core start with
 * `x.` (`x.progress.set`), like their "/" commands start with `x`.
 */
export interface AutomationEntry {
  readonly id: string;
  /** English, marked with `msg`; translated when shown. */
  readonly label: string;
  readonly description?: string;
  readonly settings?: readonly AutomationSetting[];
  /** Names the next steps can read as `{{steps.<id>.<name>}}`. */
  readonly outputs?: readonly string[];
  /** `local`: a device can run it alone, without a network; `server`; or `both`. */
  readonly where: "local" | "server" | "both";
}

export interface AutomationTrigger extends AutomationEntry {
  /** A person is behind each run (a button, a page change): it uses their rights. */
  readonly personal?: boolean;
}

export interface AutomationCondition extends AutomationEntry {
  /** How the device checks it, for `local` and `both` conditions. */
  readonly check?: (
    context: AutomationLocalContext,
    config: Readonly<Record<string, unknown>>,
  ) => boolean | Promise<boolean>;
}

export interface AutomationAction extends AutomationEntry {
  /** How the device runs it, for `local` and `both` actions. */
  readonly run?: (
    context: AutomationLocalContext,
    config: Readonly<Record<string, unknown>>,
  ) => Promise<Readonly<Record<string, unknown>> | undefined>;
}

/** What a module adds to the automation catalogs; the server side declares the same ids. */
export interface AutomationContributions {
  readonly triggers?: readonly AutomationTrigger[];
  readonly conditions?: readonly AutomationCondition[];
  readonly actions?: readonly AutomationAction[];
}

export interface TrameoModule {
  /** Stable id, for example "core" or "progress". */
  readonly id: string;
  readonly name: string;
  /**
   * Range of the module API it was written for (`^1.0`, ADR 0048). Outside it the module
   * is refused, and its blocks stay in documents as unsupported blocks.
   */
  readonly api?: string;
  readonly blocks?: readonly BlockDefinition[];
  readonly marks?: readonly MarkDefinition[];
  /** Extensions without a node or mark (shortcuts, behaviors, shared attributes). */
  readonly extensions?: readonly AnyExtension[];
  /** Formatting bar buttons not tied to a mark (alignment…). */
  readonly toolbar?: readonly ToolbarItem[];
  /**
   * Translations of the module's texts (ADR 0027), per language: English text → translation.
   * Registered in the namespace named by the module id when the module loads. Titles,
   * descriptions, keywords and groups of the module's entries stay English (marked with
   * `msg`) and are translated when shown.
   */
  readonly messages?: Catalogs;
  /** Triggers, conditions and actions for automations (#226, ADR 0044). */
  readonly automations?: AutomationContributions;
}

/** Typing helper to write a module. */
export function defineModule(module: TrameoModule): TrameoModule {
  return module;
}
