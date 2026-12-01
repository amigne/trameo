/**
 * Colonnes : de deux à dix colonnes côte à côte, chacune contenant des blocs. La largeur
 * d'une colonne est une part relative (`width`, 1 par défaut) réglée en tirant la poignée
 * entre deux colonnes. Sur un écran étroit, les colonnes s'empilent.
 *
 * En Markdown, qui n'a pas de colonnes, leur contenu est écrit l'un après l'autre.
 */
import { type Editor, mergeAttributes, Node } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { TextSelection } from "@tiptap/pm/state";
import type { NodeView } from "@tiptap/pm/view";
import type { BlockDefinition, BlockNode, ToolbarItem } from "@trameo/editor";
import {
  BetweenVerticalEnd,
  BetweenVerticalStart,
  Columns2,
  Columns3,
  Columns4,
  Rows3,
  SquareSplitHorizontal,
  Trash2,
} from "lucide-react";

export const MIN_COLUMNS = 2;
export const MAX_COLUMNS = 10;
/** Part minimale d'une colonne, relative à la largeur moyenne. */
const MIN_WIDTH = 0.2;

/** Part relative valide (nombre fini et positif), ou 1. */
export function widthOf(value: unknown): number {
  const n = typeof value === "number" ? value : typeof value === "string" ? Number(value) : NaN;
  return Number.isFinite(n) && n > 0 ? Math.min(Math.max(n, MIN_WIDTH), 50) : 1;
}

function round(n: number): number {
  return Math.round(n * 1000) / 1000;
}

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    columns: {
      /** Insère `count` colonnes vides à la place du bloc courant (s'il est vide) ou après. */
      insertColumns: (count: number) => ReturnType;
      /** Ajoute une colonne vide à gauche ou à droite de celle du curseur. */
      addColumn: (side: "before" | "after") => ReturnType;
      /** Supprime la colonne du curseur ; sous deux colonnes, le contenu sort des colonnes. */
      deleteColumnBlock: () => ReturnType;
      /** Remet toutes les colonnes à la même largeur. */
      equalizeColumns: () => ReturnType;
      /** Retire les colonnes : leur contenu est remis à la suite, dans l'ordre. */
      unwrapColumns: () => ReturnType;
    };
  }
}

/** Colonne et groupe de colonnes qui contiennent le curseur. */
function around(editor: Editor | { state: Editor["state"] }) {
  const { $from } = editor.state.selection;
  for (let depth = $from.depth; depth > 1; depth--) {
    if ($from.node(depth).type.name === "column" && $from.node(depth - 1).type.name === "columns") {
      return {
        columns: $from.node(depth - 1),
        columnsPos: $from.before(depth - 1),
        column: $from.node(depth),
        columnPos: $from.before(depth),
        index: $from.index(depth - 1),
      };
    }
  }
  return null;
}

class ColumnView implements NodeView {
  dom: HTMLElement;
  contentDOM: HTMLElement;
  #handle: HTMLElement;
  #node: PMNode;

  constructor(
    node: PMNode,
    private readonly editor: Editor,
    private readonly getPos: () => number | undefined,
  ) {
    this.#node = node;
    this.dom = document.createElement("div");
    this.dom.className = "trameo-column";
    this.dom.dataset.type = "column";
    this.contentDOM = document.createElement("div");
    this.contentDOM.className = "trameo-column-content";
    this.#handle = document.createElement("div");
    this.#handle.className = "trameo-column-resize";
    this.#handle.contentEditable = "false";
    this.#handle.setAttribute("aria-hidden", "true");
    this.#handle.title = "Tirer pour changer la largeur";
    this.#handle.addEventListener("pointerdown", this.#startResize);
    this.dom.append(this.contentDOM, this.#handle);
    this.#apply();
  }

  #apply() {
    const width = widthOf(this.#node.attrs.width);
    this.dom.style.flexGrow = String(width);
    this.dom.dataset.width = String(width);
  }

  #startResize = (event: PointerEvent) => {
    if (!this.editor.isEditable || event.button !== 0) return;
    const next = this.dom.nextElementSibling as HTMLElement | null;
    const parent = this.dom.parentElement;
    if (!next || !parent) return;
    event.preventDefault();
    const pos = this.getPos();
    if (pos === undefined) return;
    const $pos = this.editor.state.doc.resolve(pos);
    const index = $pos.index();
    const group = $pos.parent;
    const nextNode = group.maybeChild(index + 1);
    if (!nextNode) return;
    const first = widthOf(this.#node.attrs.width);
    const total = first + widthOf(nextNode.attrs.width);
    const pixels = this.dom.getBoundingClientRect().width + next.getBoundingClientRect().width;
    const startX = event.clientX;
    const average =
      [...group.content.content].reduce((s, c) => s + widthOf(c.attrs.width), 0) / group.childCount;
    const min = MIN_WIDTH * average;
    let left = first;
    this.#handle.setPointerCapture(event.pointerId);
    this.dom.classList.add("is-resizing");

    const move = (e: PointerEvent) => {
      const ratio = pixels > 0 ? (e.clientX - startX) / pixels : 0;
      left = Math.min(Math.max(first + ratio * total, min), total - min);
      this.dom.style.flexGrow = String(left);
      next.style.flexGrow = String(total - left);
    };
    const end = () => {
      this.#handle.removeEventListener("pointermove", move);
      this.#handle.removeEventListener("pointerup", end);
      this.#handle.removeEventListener("pointercancel", end);
      this.dom.classList.remove("is-resizing");
      const at = this.getPos();
      if (at === undefined || Math.abs(left - first) < 0.001) {
        this.#apply();
        return;
      }
      const { tr } = this.editor.state;
      const after = at + this.#node.nodeSize;
      const following = tr.doc.nodeAt(after);
      tr.setNodeAttribute(at, "width", round(left));
      if (following?.type.name === "column")
        tr.setNodeAttribute(after, "width", round(total - left));
      this.editor.view.dispatch(tr);
    };
    this.#handle.addEventListener("pointermove", move);
    this.#handle.addEventListener("pointerup", end);
    this.#handle.addEventListener("pointercancel", end);
  };

  update(node: PMNode) {
    if (node.type !== this.#node.type) return false;
    this.#node = node;
    this.#apply();
    return true;
  }

  ignoreMutation(mutation: MutationRecord | { type: "selection"; target: globalThis.Node }) {
    if (mutation.type === "selection") return false;
    // Les changements de style (largeur pendant le glissement) ne touchent pas au document.
    return !this.contentDOM.contains(mutation.target) || mutation.type === "attributes";
  }

  stopEvent(event: Event) {
    return event.target === this.#handle;
  }

  destroy() {
    this.#handle.removeEventListener("pointerdown", this.#startResize);
  }
}

export const Column = Node.create({
  name: "column",
  content: "block+",
  isolating: true,
  defining: true,
  addAttributes() {
    return {
      width: {
        default: null,
        parseHTML: (element: HTMLElement) => {
          const value = element.getAttribute("data-width");
          return value === null ? null : widthOf(value);
        },
        renderHTML: (attributes: Record<string, unknown>) =>
          attributes.width == null ? {} : { "data-width": widthOf(attributes.width) },
      },
    };
  },
  parseHTML: () => [{ tag: 'div[data-type="column"]' }],
  renderHTML: ({ node, HTMLAttributes }) => [
    "div",
    mergeAttributes(HTMLAttributes, {
      "data-type": "column",
      class: "trameo-column",
      style: `flex-grow: ${widthOf(node.attrs.width)}`,
    }),
    0,
  ],
  addNodeView() {
    return ({ node, editor, getPos }) => new ColumnView(node, editor, getPos);
  },
});

function emptyColumn(editor: Editor, width: number | null = null): PMNode {
  const { column, paragraph } = editor.schema.nodes;
  if (!column || !paragraph) throw new Error("Schéma sans colonnes");
  return column.create({ width }, paragraph.create());
}

export const Columns = Node.create({
  name: "columns",
  group: "block",
  content: `column{${MIN_COLUMNS},${MAX_COLUMNS}}`,
  defining: true,
  isolating: true,
  parseHTML: () => [{ tag: 'div[data-type="columns"]' }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes(HTMLAttributes, { "data-type": "columns", class: "trameo-columns" }),
    0,
  ],
  addCommands() {
    return {
      insertColumns:
        (count) =>
        ({ editor, state, tr, dispatch }) => {
          const n = Math.min(Math.max(Math.trunc(count), MIN_COLUMNS), MAX_COLUMNS);
          const type = state.schema.nodes.columns;
          if (!type) return false;
          const node = type.create(
            null,
            Array.from({ length: n }, () => emptyColumn(editor as Editor)),
          );
          const { $from } = state.selection;
          const block = $from.parent;
          const depth = $from.depth;
          if (depth < 1) return false;
          const start = $from.before(depth);
          const replace = block.isTextblock && block.content.size === 0;
          const at = replace ? start : $from.after(depth);
          if (!dispatch) return true;
          if (replace) tr.replaceWith(start, start + block.nodeSize, node);
          else tr.insert(at, node);
          // Curseur dans le premier paragraphe de la première colonne.
          tr.setSelection(TextSelection.near(tr.doc.resolve(at + 3)));
          tr.scrollIntoView();
          return true;
        },
      addColumn:
        (side) =>
        ({ editor, state, tr, dispatch }) => {
          const place = around({ state });
          if (!place || place.columns.childCount >= MAX_COLUMNS) return false;
          if (!dispatch) return true;
          const at = side === "before" ? place.columnPos : place.columnPos + place.column.nodeSize;
          tr.insert(at, emptyColumn(editor as Editor));
          tr.setSelection(TextSelection.near(tr.doc.resolve(at + 2)));
          return true;
        },
      deleteColumnBlock:
        () =>
        ({ state, tr, dispatch }) => {
          const place = around({ state });
          if (!place) return false;
          if (!dispatch) return true;
          if (place.columns.childCount > MIN_COLUMNS) {
            tr.delete(place.columnPos, place.columnPos + place.column.nodeSize);
            const target = Math.min(place.columnPos, tr.doc.content.size - 1);
            tr.setSelection(TextSelection.near(tr.doc.resolve(target)));
            return true;
          }
          // Deux colonnes : celle qui reste sort des colonnes.
          const kept = place.columns.child(place.index === 0 ? 1 : 0);
          tr.replaceWith(place.columnsPos, place.columnsPos + place.columns.nodeSize, kept.content);
          tr.setSelection(TextSelection.near(tr.doc.resolve(place.columnsPos + 1)));
          return true;
        },
      equalizeColumns:
        () =>
        ({ state, tr, dispatch }) => {
          const place = around({ state });
          if (!place) return false;
          if (!dispatch) return true;
          let pos = place.columnsPos + 1;
          place.columns.forEach((column) => {
            tr.setNodeAttribute(pos, "width", null);
            pos += column.nodeSize;
          });
          return true;
        },
      unwrapColumns:
        () =>
        ({ state, tr, dispatch }) => {
          const place = around({ state });
          if (!place) return false;
          if (!dispatch) return true;
          const blocks: PMNode[] = [];
          place.columns.forEach((column) => {
            column.forEach((child) => {
              blocks.push(child);
            });
          });
          tr.replaceWith(place.columnsPos, place.columnsPos + place.columns.nodeSize, blocks);
          tr.setSelection(TextSelection.near(tr.doc.resolve(place.columnsPos + 1)));
          return true;
        },
    };
  },
});

function tool(
  id: string,
  title: string,
  icon: ToolbarItem["icon"],
  run: (editor: Editor) => void,
): ToolbarItem {
  return { id, title, icon, run, isActive: () => false };
}

const columnTools: readonly ToolbarItem[] = [
  tool("column-before", "Ajouter une colonne à gauche", BetweenVerticalStart, (e) =>
    e.chain().focus().addColumn("before").run(),
  ),
  tool("column-after", "Ajouter une colonne à droite", BetweenVerticalEnd, (e) =>
    e.chain().focus().addColumn("after").run(),
  ),
  tool("column-equal", "Largeurs égales", SquareSplitHorizontal, (e) =>
    e.chain().focus().equalizeColumns().run(),
  ),
  tool("column-unwrap", "Retirer les colonnes (garder le contenu)", Rows3, (e) =>
    e.chain().focus().unwrapColumns().run(),
  ),
  tool("column-delete", "Supprimer la colonne et son contenu", Trash2, (e) =>
    e.chain().focus().deleteColumnBlock().run(),
  ),
];

/** Le bloc courant peut-il recevoir des colonnes ? Pas de colonnes dans des colonnes. */
function canInsert(editor: Editor): boolean {
  return around(editor) === null;
}

const icons = { 2: Columns2, 3: Columns3, 4: Columns4 } as const;

export const columns: BlockDefinition = {
  type: "columns",
  version: 1,
  extensions: [Columns],
  toMarkdown: (node, ctx) => ctx.blocks(node.content),
  contextToolbar: { label: "Colonnes", items: columnTools },
  slash: ([2, 3, 4] as const).map((n) => ({
    id: `columns-${n}`,
    command: `columns${n}`,
    title: `${n} colonnes`,
    description: "Des blocs côte à côte",
    keywords: ["colonnes", "columns", "côte à côte", "mise en page", "layout", String(n)],
    icon: icons[n],
    group: "Autres blocs",
    isAvailable: canInsert,
    run: (editor, range) => editor.chain().focus().deleteRange(range).insertColumns(n).run(),
  })),
};

export const column: BlockDefinition = {
  type: "column",
  version: 1,
  extensions: [Column],
  toMarkdown: (node: BlockNode, ctx) => ctx.blocks(node.content),
};

export const columnBlocks: readonly BlockDefinition[] = [columns, column];
