/**
 * Préservation des blocs et marques inconnus.
 *
 * Un appareil peut ouvrir une page qui contient un bloc d'un module qu'il n'a pas (module
 * retiré, version plus ancienne de Trameo). Par défaut, y-prosemirror supprime du document
 * partagé tout nœud que le schéma de l'éditeur ne connaît pas, ce qui détruirait le travail
 * des autres. On analyse donc le fragment Yjs avant de créer l'éditeur, et on déclare, pour
 * chaque type inconnu, un nœud ou une marque « opaque » du même nom : affiché comme un bloc
 * non pris en charge, conservé tel quel, avec ses attributs et son contenu.
 *
 * Si un bloc inconnu arrive pendant l'édition, `watchUnknown` le signale et l'éditeur est
 * recréé avec le schéma complété. En attendant, `enableContentCheck` empêche y-prosemirror
 * d'effacer ce qu'il ne sait pas afficher.
 */
import { type AnyExtension, Mark, Node } from "@tiptap/core";
import type { Schema } from "@tiptap/pm/model";
import * as Y from "yjs";

export interface UnknownNode {
  readonly name: string;
  /** Le nœud apparaît au milieu du texte (mention, étiquette…), et non comme un bloc. */
  readonly inline: boolean;
  /** Expression de contenu ProseMirror déduite des enfants rencontrés. */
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
  /** Change dès que le schéma doit être complété. */
  readonly signature: string;
}

export interface KnownSchema {
  readonly nodes: ReadonlySet<string>;
  readonly marks: ReadonlySet<string>;
  /** Nœuds dont le contenu est du texte (paragraphe, titre…). */
  readonly textblocks: ReadonlySet<string>;
}

export const EMPTY_UNKNOWN: UnknownContent = { nodes: [], marks: [], signature: "" };

export function knownSchema(schema: Schema): KnownSchema {
  const nodes = new Set<string>();
  const textblocks = new Set<string>();
  for (const [name, type] of Object.entries(schema.nodes)) {
    nodes.add(name);
    if (type.inlineContent) textblocks.add(name);
  }
  return { nodes, marks: new Set(Object.keys(schema.marks)), textblocks };
}

/** y-prosemirror suffixe parfois le nom d'une marque (`comment--a1b2`) pour les chevauchements. */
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

export function scanUnknown(fragment: Y.XmlFragment, known: KnownSchema): UnknownContent {
  const scanner = new Scanner(known);
  scanner.walk(fragment, false);
  const nodes: UnknownNode[] = [...scanner.nodes.entries()]
    .filter(([name]) => VALID_NAME.test(name))
    .sort(([a], [b]) => (a < b ? -1 : 1))
    .map(([name, c]) => {
      // Texte et nœuds en ligne : « inline* ». Sinon, exactement les enfants rencontrés.
      // Un nom avec tiret ne peut pas figurer dans une expression de contenu : on passe par
      // son groupe (les nœuds opaques sont dans « block » ou « inline »).
      const children = [
        ...new Set(
          [...c.children]
            .filter((n) => VALID_NAME.test(n))
            .map((n) => (/^\w+$/.test(n) ? n : "block")),
        ),
      ].sort();
      const content = c.text ? "inline*" : children.length ? `(${children.join(" | ")})*` : "";
      return { name, inline: c.inline, content, attrs: [...c.attrs].sort() };
    });
  const marks: UnknownMark[] = [...scanner.marks.entries()]
    .filter(([name]) => VALID_NAME.test(name))
    .sort(([a], [b]) => (a < b ? -1 : 1))
    .map(([name, attrs]) => ({ name, attrs: [...attrs].sort() }));
  const signature = nodes.length || marks.length ? JSON.stringify({ nodes, marks }) : "";
  return { nodes, marks, signature };
}

/**
 * Appelle `onChange` quand un contenu inconnu apparaît dans le fragment. Seules les parties
 * modifiées sont analysées, pour que la frappe reste rapide sur une longue page.
 */
export function watchUnknown(
  fragment: Y.XmlFragment,
  known: KnownSchema,
  current: () => UnknownContent,
  onChange: (next: UnknownContent) => void,
): () => void {
  const handler = (events: Array<Y.YEvent<Y.AbstractType<unknown>>>) => {
    const scanner = new Scanner({
      nodes: new Set([...known.nodes, ...current().nodes.map((n) => n.name)]),
      marks: new Set([...known.marks, ...current().marks.map((m) => m.name)]),
      textblocks: known.textblocks,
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

/** Nœuds et marques opaques qui gardent intact ce que l'éditeur ne sait pas afficher. */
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
            : `Bloc « ${spec.name} » non pris en charge ici`;
          dom.append(title);
          const preview = node.textContent.trim();
          if (preview && !spec.inline) {
            const text = document.createElement("span");
            text.className = "trameo-unknown-text";
            text.textContent = preview.length > 200 ? `${preview.slice(0, 200)}…` : preview;
            dom.append(text);
          }
          dom.title =
            "Ce bloc vient d'un module absent sur cet appareil. Il est conservé tel quel.";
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
