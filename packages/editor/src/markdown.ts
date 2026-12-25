/**
 * Generic ProseMirror JSON → Markdown and plain text conversion.
 *
 * Exact mirror of `server/src/trameo/blocks/markdown.py`: any rule changed here must be
 * changed there too, and the cases of `fixtures/blocks` check it on both sides.
 */
import type {
  BlockDefinition,
  BlockNode,
  MarkDefinition,
  MarkdownContext,
  MarkdownOptions,
  MarkNode,
} from "./contract.ts";
import { storedVersion } from "./migrations.ts";

const INLINE_ESCAPE = /[\\`*_[\]~<]/g;
const LINE_START = /^(#|>|-|\+|\d+[.)])/;

export function escapeMarkdown(text: string): string {
  return text.replace(INLINE_ESCAPE, "\\$&");
}

/** Keeps a line of text from being read as a heading, a quote or a list. */
export function escapeLineStart(text: string): string {
  const match = LINE_START.exec(text);
  if (!match) return text;
  const token = match[1] as string;
  if (/^\d/.test(token)) {
    return `${token.slice(0, -1)}\\${token.slice(-1)}${text.slice(token.length)}`;
  }
  return `\\${text}`;
}

export function indentLines(text: string, prefix: string, first: string = prefix): string {
  return text
    .split("\n")
    .map((line, i) => {
      const p = i === 0 ? first : prefix;
      return line === "" ? p.trimEnd() : p + line;
    })
    .join("\n");
}

/** Stable JSON (sorted keys): identical to `json.dumps(sort_keys=True)` on the server. */
export function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(stableJson).join(",")}]`;
  if (value !== null && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, v]) => v !== undefined)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${stableJson(v)}`).join(",")}}`;
  }
  return JSON.stringify(value) ?? "null";
}

function sameMark(a: MarkNode, b: MarkNode): boolean {
  return a.type === b.type && stableJson(a.attrs ?? {}) === stableJson(b.attrs ?? {});
}

/**
 * Characters a conversion may add from outside the content it converts (titles of pages,
 * tables of contents), all of them together.
 */
const MAX_ADDED = 2_000_000;

export class MarkdownSerializer implements MarkdownContext {
  readonly #blocks: ReadonlyMap<string, BlockDefinition>;
  readonly #marks: ReadonlyMap<string, MarkDefinition>;
  /** Opening order of marks: the order of their declaration in the modules. */
  readonly #markRank: ReadonlyMap<string, number>;

  constructor(
    blocks: ReadonlyMap<string, BlockDefinition>,
    marks: ReadonlyMap<string, MarkDefinition>,
  ) {
    this.#blocks = blocks;
    this.#marks = marks;
    this.#markRank = new Map([...marks.keys()].map((type, i) => [type, i]));
  }

  /** Footnotes met during the current conversion. */
  #footnotes: string[] = [];
  #options: MarkdownOptions = {};
  #root: BlockNode | null = null;
  #added = 0;
  readonly #whole = new Map<(doc: BlockNode) => string, string>();

  /** Document being converted (the table of contents reads its headings). */
  get root(): BlockNode | null {
    return this.#root;
  }

  /**
   * Full document: blocks separated by an empty line, ending with a line break, and
   * followed by the definitions of the footnotes.
   */
  document(doc: BlockNode, options: MarkdownOptions = {}): string {
    this.#footnotes = [];
    this.#options = options;
    this.#root = doc;
    this.#added = 0;
    try {
      const body = this.blocks(doc.content);
      const notes = this.#footnotes.map((note, i) =>
        indentLines(escapeMarkdown(note), "    ", `[^${i + 1}]: `),
      );
      const parts = [body, notes.join("\n")].filter((part) => part !== "");
      return parts.length === 0 ? "" : `${parts.join("\n\n")}\n`;
    } finally {
      this.#footnotes = [];
      this.#options = {};
      this.#root = null;
      this.#whole.clear();
    }
  }

  /** Counts a text added from outside the content; false past `MAX_ADDED`. */
  #roomFor(text: string): boolean {
    this.#added += text.length;
    return this.#added <= MAX_ADDED;
  }

  ofDocument(write: (doc: BlockNode) => string): string {
    if (!this.#root) return "";
    const text = this.#whole.get(write) ?? write(this.#root);
    this.#whole.set(write, text);
    return this.#roomFor(text) ? text : "";
  }

  footnote(text: string): string {
    this.#footnotes.push(text);
    return `[^${this.#footnotes.length}]`;
  }

  pageTitle(id: string): string | null {
    const title = this.#options.pageTitle?.(id) ?? null;
    return title !== null && this.#roomFor(title) ? title : null;
  }

  pageAliases(id: string): readonly string[] | null {
    return this.#options.pageAliases?.(id) ?? null;
  }

  documentText(doc: BlockNode): string {
    return this.text(doc).trim();
  }

  blocks(nodes: readonly BlockNode[] | undefined, separator = "\n\n"): string {
    return (nodes ?? [])
      .map((node) => this.block(node))
      .filter((part) => part !== "")
      .join(separator);
  }

  /** The block's definition, unless the block is newer than its module (#227). */
  #definition(node: BlockNode): BlockDefinition | undefined {
    const definition = this.#blocks.get(node.type);
    return definition && storedVersion(node.attrs) <= definition.version ? definition : undefined;
  }

  block(node: BlockNode): string {
    const definition = this.#definition(node);
    if (definition?.toMarkdown) return definition.toMarkdown(node, this);
    return this.#fallback(node);
  }

  /** Block without a conversion (missing module or a block that declares none). */
  #fallback(node: BlockNode): string {
    const content = node.content ?? [];
    if (content.length === 0) {
      return `<!-- trameo:${node.type} ${stableJson(node.attrs ?? {})} -->`;
    }
    if (content.some((child) => child.type === "text")) return this.inline(node);
    return this.blocks(content);
  }

  inline(node: BlockNode): string {
    let out = "";
    let open: MarkNode[] = [];
    const close = (keep: number) => {
      while (open.length > keep) {
        const mark = open.pop() as MarkNode;
        out += this.#marks.get(mark.type)?.markdown?.close(mark.attrs ?? {}) ?? "";
      }
    };
    for (const child of node.content ?? []) {
      const marks = (child.marks ?? [])
        .filter((m) => this.#marks.get(m.type)?.markdown)
        .sort((a, b) => (this.#markRank.get(a.type) ?? 0) - (this.#markRank.get(b.type) ?? 0));
      let common = 0;
      while (
        common < open.length &&
        common < marks.length &&
        sameMark(open[common] as MarkNode, marks[common] as MarkNode)
      ) {
        common++;
      }
      close(common);
      for (const mark of marks.slice(common)) {
        out += this.#marks.get(mark.type)?.markdown?.open(mark.attrs ?? {}) ?? "";
        open.push(mark);
      }
      if (child.type === "text") {
        const raw = open.some((m) => this.#marks.get(m.type)?.markdown?.raw);
        out += raw ? (child.text ?? "") : escapeMarkdown(child.text ?? "");
      } else {
        out += this.block(child);
      }
    }
    close(0);
    open = [];
    return out;
  }

  text(node: BlockNode): string {
    if (node.type === "text") return node.text ?? "";
    const definition = this.#definition(node);
    if (definition?.plainText) return definition.plainText(node, this);
    const content = node.content ?? [];
    const inline = content.some((child) => child.type === "text");
    return content.map((child) => this.text(child)).join(inline ? "" : "\n");
  }

  /**
   * Past `MAX_ADDED`, the text is left as it is: each level of nesting would write the
   * prefix on every line again.
   */
  indent(text: string, prefix: string, first?: string): string {
    let lines = 1;
    for (let at = text.indexOf("\n"); at >= 0; at = text.indexOf("\n", at + 1)) lines++;
    this.#added += lines * prefix.length;
    if (this.#added > MAX_ADDED) return (first ?? prefix) + text;
    return indentLines(text, prefix, first);
  }

  escape(text: string): string {
    return escapeMarkdown(text);
  }
}
