/**
 * Preservation of unknown blocks and marks.
 *
 * A device may open a page that holds a block of a module it lacks (module removed, older
 * version of Trameo). By default, y-prosemirror removes from the shared document any node
 * the editor's schema does not know, which would destroy the others' work. So the Yjs
 * fragment is analyzed before creating the editor, and for each unknown type an "opaque"
 * node or mark of the same name is declared: shown as an unsupported block, kept as is,
 * with its attributes and content.
 *
 * If an unknown block arrives while editing, `watchUnknown` reports it and the editor is
 * created again with the completed schema. Meanwhile, `enableContentCheck` keeps
 * y-prosemirror from erasing what it cannot show.
 */
import { type AnyExtension, Mark, Node } from "@tiptap/core";
import type { Schema } from "@tiptap/pm/model";
import * as Y from "yjs";
import { t } from "./i18n.ts";

export interface UnknownNode {
  readonly name: string;
  /** The node appears in the middle of the text (mention, label…), not as a block. */
  readonly inline: boolean;
  /** ProseMirror content expression derived from the children met. */
  readonly content: string;
  readonly attrs: readonly string[];
}

export interface UnknownMark {
  readonly name: string;
  readonly attrs: readonly string[];
}

export interface UnknownContent {
  readonly nodes: readonly UnknownNode[];
  readonly marks: readonly UnknownMark[];
  /** Changes as soon as the schema must be completed. */
  readonly signature: string;
}

export interface KnownSchema {
  readonly nodes: ReadonlySet<string>;
  readonly marks: ReadonlySet<string>;
  /** Nodes whose content is text (paragraph, heading…). */
  readonly textblocks: ReadonlySet<string>;
  /** Nodes that appear in the middle of the text. */
  readonly inlines: ReadonlySet<string>;
  /** Groups the content expressions of the schema name. */
  readonly groups: ReadonlySet<string>;
}

export const EMPTY_UNKNOWN: UnknownContent = { nodes: [], marks: [], signature: "" };

export function knownSchema(schema: Schema): KnownSchema {
  const nodes = new Set<string>();
  const textblocks = new Set<string>();
  const inlines = new Set<string>();
  const groups = new Set(["block", "inline"]);
  for (const [name, type] of Object.entries(schema.nodes)) {
    nodes.add(name);
    if (type.inlineContent) textblocks.add(name);
    if (type.isInline) inlines.add(name);
    for (const group of type.spec.group?.split(/\s+/) ?? []) if (group) groups.add(group);
  }
  return { nodes, marks: new Set(Object.keys(schema.marks)), textblocks, inlines, groups };
}

/** y-prosemirror sometimes suffixes a mark's name (`comment--a1b2`) for overlaps. */
function markName(attribute: string): string {
  return attribute.split("--")[0] as string;
}

interface Collected {
  inline: boolean;
  children: Set<string>;
  text: boolean;
  attrs: Set<string>;
}

class Scanner {
  readonly nodes = new Map<string, Collected>();
  readonly marks = new Map<string, Set<string>>();

  constructor(private readonly known: KnownSchema) {}

  walk(type: Y.XmlFragment | Y.XmlElement, parentIsText: boolean): void {
    const children = type.toArray();
    const hasText = parentIsText || children.some((c) => c instanceof Y.XmlText);
    if (type instanceof Y.XmlElement && !this.known.nodes.has(type.nodeName)) {
      const entry = this.#entry(type.nodeName);
      for (const key of Object.keys(type.getAttributes())) entry.attrs.add(key);
      for (const child of children) {
        if (child instanceof Y.XmlText) entry.text = true;
        else if (child instanceof Y.XmlElement) entry.children.add(child.nodeName);
      }
    }
    for (const child of children) {
      if (child instanceof Y.XmlText) this.#text(child);
      else if (child instanceof Y.XmlElement) {
        const inText =
          hasText || (type instanceof Y.XmlElement && this.known.textblocks.has(type.nodeName));
        if (!this.known.nodes.has(child.nodeName) && inText)
          this.#entry(child.nodeName).inline = true;
        this.walk(child, false);
      }
    }
  }

  #entry(name: string): Collected {
    let entry = this.nodes.get(name);
    if (!entry) {
      entry = { inline: false, children: new Set(), text: false, attrs: new Set() };
      this.nodes.set(name, entry);
    }
    return entry;
  }

  #text(text: Y.XmlText): void {
    for (const op of text.toDelta() as Array<{ attributes?: Record<string, unknown> }>) {
      for (const [attribute, value] of Object.entries(op.attributes ?? {})) {
        const name = markName(attribute);
        if (this.known.marks.has(name)) continue;
        const attrs = this.marks.get(name) ?? new Set<string>();
        if (value !== null && typeof value === "object") {
          for (const key of Object.keys(value)) attrs.add(key);
        }
        this.marks.set(name, attrs);
      }
    }
  }
}

const VALID_NAME = /^[A-Za-z][\w-]*$/;

/**
 * What the schema must be completed with. A name that would make it invalid is left out: a
 * node named like a mark or a group, a mark named like a node. What bears it is then not
 * shown, but it stays in the document (`enableContentCheck`), and the rest of the page opens.
 */
export function scanUnknown(fragment: Y.XmlFragment, known: KnownSchema): UnknownContent {
  const scanner = new Scanner(known);
  scanner.walk(fragment, false);
  const declared = new Map(
    [...scanner.nodes.entries()].filter(
      ([name]) => VALID_NAME.test(name) && !known.marks.has(name) && !known.groups.has(name),
    ),
  );
  const isInline = (name: string) => declared.get(name)?.inline ?? known.inlines.has(name);
  const nodes: UnknownNode[] = [...declared.entries()]
    .sort(([a], [b]) => (a < b ? -1 : 1))
    .map(([name, c]) => {
      // Text and inline nodes: "inline*". Otherwise, exactly the children met. A name with
      // a dash cannot appear in a content expression: go through its group (opaque nodes
      // are in "block" or "inline"). An expression cannot hold both kinds: with a block among
      // them, only the blocks.
      const met = [...c.children].filter((n) => declared.has(n) || known.nodes.has(n));
      const inline = met.length > 0 && met.every(isInline);
      const children = [
        ...new Set(
          met
            .filter((n) => isInline(n) === inline)
            .map((n) => (/^\w+$/.test(n) ? n : inline ? "inline" : "block")),
        ),
      ].sort();
      const content = c.text ? "inline*" : children.length ? `(${children.join(" | ")})*` : "";
      return { name, inline: c.inline, content, attrs: [...c.attrs].sort() };
    });
  const marks: UnknownMark[] = [...scanner.marks.entries()]
    .filter(([name]) => VALID_NAME.test(name) && !known.nodes.has(name) && !declared.has(name))
    .sort(([a], [b]) => (a < b ? -1 : 1))
    .map(([name, attrs]) => ({ name, attrs: [...attrs].sort() }));
  const signature = nodes.length || marks.length ? JSON.stringify({ nodes, marks }) : "";
  return { nodes, marks, signature };
}

/**
 * Calls `onChange` when unknown content appears in the fragment. Only the changed parts
 * are analyzed, so that typing stays fast on a long page.
 */
export function watchUnknown(
  fragment: Y.XmlFragment,
  known: KnownSchema,
  current: () => UnknownContent,
  onChange: (next: UnknownContent) => void,
): () => void {
  const handler = (events: Array<Y.YEvent<Y.AbstractType<unknown>>>) => {
    const scanner = new Scanner({
      ...known,
      nodes: new Set([...known.nodes, ...current().nodes.map((n) => n.name)]),
      marks: new Set([...known.marks, ...current().marks.map((m) => m.name)]),
    });
    for (const event of events) {
      const target = event.target;
      if (target instanceof Y.XmlText) {
        const parent = target.parent;
        if (parent instanceof Y.XmlElement || parent instanceof Y.XmlFragment)
          scanner.walk(parent, false);
      } else if (target instanceof Y.XmlElement || target instanceof Y.XmlFragment) {
        scanner.walk(target, false);
      }
    }
    if (scanner.nodes.size || scanner.marks.size) onChange(scanUnknown(fragment, known));
  };
  fragment.observeDeep(handler);
  return () => fragment.unobserveDeep(handler);
}

function declaredAttrs(names: readonly string[]) {
  return Object.fromEntries(names.map((name) => [name, { default: null }]));
}

function label(name: string, dom: HTMLElement): void {
  dom.setAttribute("data-unknown-block", name);
  dom.setAttribute("contenteditable", "false");
}

/** Opaque nodes and marks that keep intact what the editor cannot show. */
export function preservingExtensions(unknown: UnknownContent): AnyExtension[] {
  const extensions: AnyExtension[] = unknown.nodes.map((spec) =>
    Node.create({
      name: spec.name,
      group: spec.inline ? "inline" : "block",
      inline: spec.inline,
      atom: true,
      selectable: true,
      draggable: !spec.inline,
      ...(spec.content ? { content: spec.content } : {}),
      addAttributes: () => declaredAttrs(spec.attrs),
      parseHTML: () => [],
      renderHTML: () => [spec.inline ? "span" : "div", { "data-unknown-block": spec.name }],
      addNodeView:
        () =>
        ({ node }) => {
          const dom = document.createElement(spec.inline ? "span" : "div");
          label(spec.name, dom);
          dom.className = spec.inline ? "trameo-unknown trameo-unknown-inline" : "trameo-unknown";
          const title = document.createElement("span");
          title.className = "trameo-unknown-title";
          title.textContent = spec.inline
            ? spec.name
            : t("Block “{{name}}” not supported here", { name: spec.name });
          dom.append(title);
          const preview = node.textContent.trim();
          if (preview && !spec.inline) {
            const text = document.createElement("span");
            text.className = "trameo-unknown-text";
            text.textContent = preview.length > 200 ? `${preview.slice(0, 200)}…` : preview;
            dom.append(text);
          }
          dom.title = t("This block comes from a module missing on this device. It is kept as is.");
          return { dom, ignoreMutation: () => true };
        },
    }),
  );
  for (const spec of unknown.marks) {
    extensions.push(
      Mark.create({
        name: spec.name,
        addAttributes: () => declaredAttrs(spec.attrs),
        parseHTML: () => [],
        renderHTML: () => ["span", { "data-unknown-mark": spec.name }, 0],
      }),
    );
  }
  return extensions;
}
