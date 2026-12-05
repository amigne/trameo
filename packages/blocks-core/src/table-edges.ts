/**
 * "+" bars at the edge of a table: bringing the mouse near the right edge, a vertical bar
 * adds a column at the end; near the bottom edge, a horizontal bar adds a row. As in
 * Notion.
 *
 * The bars live outside ProseMirror's DOM, in the editor's container.
 */
import { type Editor, Extension } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Plugin, PluginKey, TextSelection } from "@tiptap/pm/state";
import type { EditorView } from "@tiptap/pm/view";
import { t } from "./i18n.ts";

/** Distance (px) from the table's edge at which the bar appears. */
const REACH = 28;
const GAP = 4;
const SIZE = 16;

type Edge = "column" | "row";

/** Position (in the document) of the table whose DOM is `element`. */
function tablePos(view: EditorView, element: HTMLElement): number | null {
  try {
    const $pos = view.state.doc.resolve(view.posAtDOM(element, 0));
    for (let depth = $pos.depth; depth >= 0; depth--) {
      if ($pos.node(depth).type.name === "table") return depth === 0 ? 0 : $pos.before(depth);
    }
  } catch {
    return null;
  }
  return null;
}

/** Adds a column (or a row) after the last one, starting from the right cell. */
function addAtEnd(editor: Editor, pos: number, edge: Edge): void {
  const table = editor.state.doc.nodeAt(pos);
  if (table?.type.name !== "table") return;
  const rows: Array<{ node: PMNode; offset: number }> = [];
  table.forEach((node, offset) => {
    rows.push({ node, offset });
  });
  const row = edge === "row" ? rows[rows.length - 1] : rows[0];
  if (!row || row.node.childCount === 0) return;
  let cellOffset = 0;
  row.node.forEach((_cell, offset, index) => {
    if (index === row.node.childCount - 1) cellOffset = offset;
  });
  // table +1, row +1: start of the content of the last cell.
  const inside = pos + 1 + row.offset + 1 + cellOffset + 1;
  editor
    .chain()
    .command(({ tr }) => {
      tr.setSelection(TextSelection.near(tr.doc.resolve(inside)));
      return true;
    })
    .command(({ commands }) =>
      edge === "row" ? commands.addRowAfter() : commands.addColumnAfter(),
    )
    .focus()
    .run();
}

function makeButton(edge: Edge): HTMLButtonElement {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "trameo-table-edge";
  button.dataset.edge = edge;
  button.hidden = true;
  const label = edge === "row" ? t("Add a row") : t("Add a column");
  button.setAttribute("aria-label", label);
  button.title = label;
  button.textContent = "+";
  // The click must not take the focus away from the editor.
  button.addEventListener("mousedown", (event) => event.preventDefault());
  return button;
}

export const TableEdges = Extension.create({
  name: "trameoTableEdges",
  addProseMirrorPlugins() {
    const editor = this.editor;
    return [
      new Plugin({
        key: new PluginKey("trameoTableEdges"),
        view: (view) => {
          const container =
            (view.dom.closest(".trameo-editor") as HTMLElement | null) ?? view.dom.parentElement;
          if (!container) return {};
          const buttons = { column: makeButton("column"), row: makeButton("row") };
          let target: HTMLElement | null = null;
          container.append(buttons.column, buttons.row);

          const hide = () => {
            buttons.column.hidden = true;
            buttons.row.hidden = true;
          };

          const onMove = (event: MouseEvent) => {
            if (!editor.isEditable) return hide();
            const box = container.getBoundingClientRect();
            const { clientX: x, clientY: y } = event;
            let near: { table: HTMLElement; column: boolean; row: boolean } | null = null;
            for (const table of view.dom.querySelectorAll<HTMLElement>("table")) {
              // Only the table blocks of the page: not a table drawn inside a node view
              // (the table of a database view, #17).
              if (table.closest("[data-database-view], [contenteditable='false']")) continue;
              const r = table.getBoundingClientRect();
              const column =
                x >= r.right - 8 && x <= r.right + REACH && y >= r.top && y <= r.bottom;
              const row = y >= r.bottom - 8 && y <= r.bottom + REACH && x >= r.left && x <= r.right;
              if (column || row) {
                near = { table, column, row };
                break;
              }
            }
            if (!near) return hide();
            target = near.table;
            const r = near.table.getBoundingClientRect();
            const wrapper = near.table.closest(".tableWrapper") as HTMLElement | null;
            // Table wider than the page: the bar stays at the visible edge.
            const right = Math.min(r.right, wrapper?.getBoundingClientRect().right ?? r.right);
            Object.assign(buttons.column.style, {
              left: `${right - box.left + GAP}px`,
              top: `${r.top - box.top}px`,
              width: `${SIZE}px`,
              height: `${r.height}px`,
            });
            Object.assign(buttons.row.style, {
              left: `${r.left - box.left}px`,
              top: `${r.bottom - box.top + GAP}px`,
              width: `${right - r.left}px`,
              height: `${SIZE}px`,
            });
            buttons.column.hidden = !near.column;
            buttons.row.hidden = !near.row;
          };

          const onClick = (edge: Edge) => () => {
            if (!target || !editor.isEditable) return;
            const pos = tablePos(view, target);
            if (pos !== null) addAtEnd(editor, pos, edge);
            hide();
          };
          const onColumn = onClick("column");
          const onRow = onClick("row");
          buttons.column.addEventListener("click", onColumn);
          buttons.row.addEventListener("click", onRow);
          // The table's right edge is the editor's: follow the mouse everywhere.
          const page = view.dom.ownerDocument;
          page.addEventListener("mousemove", onMove);
          window.addEventListener("scroll", hide, true);

          return {
            update: () => {
              if (!editor.isEditable) hide();
            },
            destroy: () => {
              page.removeEventListener("mousemove", onMove);
              window.removeEventListener("scroll", hide, true);
              buttons.column.remove();
              buttons.row.remove();
            },
          };
        },
      }),
    ];
  },
});
