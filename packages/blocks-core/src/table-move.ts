/**
 * Reorder table rows and columns with the mouse (#31), as in Notion: hovering a cell shows a
 * grip on the left border of its row and one on the top border of its column. Dragging a grip
 * shows where the row (or column) will land; releasing moves it. Clicking a grip selects the
 * row (or column).
 *
 * A header row (or header column) stays first: it has no grip, and nothing can be dropped
 * before it.
 *
 * Grips live outside the ProseMirror DOM, in the editor container, like the "+" bars of
 * `table-edges.ts`. Pointer events (not HTML drag and drop) drive the drag, so it behaves the
 * same with a mouse, a pen or a finger.
 */
import { type Editor, Extension } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Plugin, PluginKey, TextSelection } from "@tiptap/pm/state";
import { CellSelection, moveTableColumn, moveTableRow, TableMap } from "@tiptap/pm/tables";
import type { EditorView } from "@tiptap/pm/view";

export type Axis = "row" | "column";

const GRIP_LONG = 20;
const GRIP_SHORT = 10;
const LINE = 2;

/** True when every cell of the first row is a header cell. */
export function hasHeaderRow(table: PMNode): boolean {
  const first = table.firstChild;
  if (!first || first.childCount === 0) return false;
  let all = true;
  first.forEach((cell) => {
    if (cell.type.name !== "tableHeader") all = false;
  });
  return all;
}

/** True when the first cell of every row is a header cell (and not just the header row). */
export function hasHeaderColumn(table: PMNode): boolean {
  if (table.childCount < 2) return false;
  let all = true;
  table.forEach((row) => {
    if (row.firstChild?.type.name !== "tableHeader") all = false;
  });
  return all;
}

/** First index a row (or column) may be moved to: after the header, if any. */
export function firstMovable(table: PMNode, axis: Axis): number {
  return (axis === "row" ? hasHeaderRow(table) : hasHeaderColumn(table)) ? 1 : 0;
}

/**
 * Final index of an item dragged from `from` and dropped in gap `gap` (gap `i` is just before
 * item `i`; gap `count` is after the last one).
 */
export function dropIndex(from: number, gap: number): number {
  return gap > from ? gap - 1 : gap;
}

/**
 * Move row (or column) `from` of the table at `tablePos` to index `to`, and select it.
 * Returns false when nothing moves (same place, header, out of range, merged cells in the way).
 */
export function moveTableItem(
  editor: Editor,
  tablePos: number,
  axis: Axis,
  from: number,
  to: number,
): boolean {
  const table = editor.state.doc.nodeAt(tablePos);
  if (table?.type.name !== "table" || from === to) return false;
  const map = TableMap.get(table);
  const count = axis === "row" ? map.height : map.width;
  const first = firstMovable(table, axis);
  if (from < first || to < first || from >= count || to >= count) return false;
  // The prosemirror-tables commands find the table from the selection: put it in the table.
  const inside = tablePos + 1 + (map.map[0] ?? 0) + 1;
  return editor
    .chain()
    .command(({ tr }) => {
      tr.setSelection(TextSelection.near(tr.doc.resolve(inside)));
      return true;
    })
    .command(({ state, dispatch }) =>
      axis === "row"
        ? moveTableRow({ from, to, pos: inside })(state, dispatch)
        : moveTableColumn({ from, to, pos: inside })(state, dispatch),
    )
    .focus()
    .run();
}

/** Select a whole row (or column), as a click on its grip does. */
export function selectTableItem(
  editor: Editor,
  tablePos: number,
  axis: Axis,
  index: number,
): boolean {
  const table = editor.state.doc.nodeAt(tablePos);
  if (table?.type.name !== "table") return false;
  const map = TableMap.get(table);
  const start = tablePos + 1;
  const [a, b] =
    axis === "row"
      ? [map.positionAt(index, 0, table), map.positionAt(index, map.width - 1, table)]
      : [map.positionAt(0, index, table), map.positionAt(map.height - 1, index, table)];
  return editor
    .chain()
    .command(({ tr }) => {
      const $a = tr.doc.resolve(start + a);
      const $b = tr.doc.resolve(start + b);
      tr.setSelection(
        axis === "row" ? CellSelection.rowSelection($a, $b) : CellSelection.colSelection($a, $b),
      );
      return true;
    })
    .focus()
    .run();
}

interface Hover {
  table: HTMLTableElement;
  tablePos: number;
  row: number;
  column: number;
}

interface Drag {
  axis: Axis;
  hover: Hover;
  from: number;
  gap: number;
  moved: boolean;
  startX: number;
  startY: number;
}

/** The table cell (and its table) under a DOM element, in the page tables only. */
function hoverAt(view: EditorView, target: EventTarget | null): Hover | null {
  if (!(target instanceof Element)) return null;
  const cell = target.closest<HTMLElement>("td, th");
  const table = cell?.closest<HTMLTableElement>("table");
  if (!cell || !table || !view.dom.contains(table)) return null;
  // Not a table drawn inside a node view (the table of a database view, #17).
  if (table.closest("[data-database-view], [contenteditable='false']")) return null;
  try {
    const $pos = view.state.doc.resolve(view.posAtDOM(cell, 0));
    for (let depth = $pos.depth; depth > 0; depth--) {
      const role = $pos.node(depth).type.spec.tableRole;
      if (role !== "cell" && role !== "header_cell") continue;
      const tableNode = $pos.node(depth - 2);
      if (tableNode.type.name !== "table") return null;
      const tableStart = $pos.start(depth - 2);
      const rect = TableMap.get(tableNode).findCell($pos.before(depth) - tableStart);
      return { table, tablePos: tableStart - 1, row: rect.top, column: rect.left };
    }
  } catch {
    return null;
  }
  return null;
}

/** Position of the table whose DOM is `table`, read again in case the document changed. */
function tablePosOf(view: EditorView, table: HTMLTableElement): number | null {
  try {
    const $pos = view.state.doc.resolve(view.posAtDOM(table, 0));
    for (let depth = $pos.depth; depth > 0; depth--) {
      if ($pos.node(depth).type.name === "table") return $pos.before(depth);
    }
  } catch {
    return null;
  }
  return null;
}

/** Edges of each row (top to bottom) or column (left to right), in viewport pixels. */
function edges(view: EditorView, hover: Hover, axis: Axis): Array<[number, number]> {
  const tableNode = view.state.doc.nodeAt(hover.tablePos);
  const box = hover.table.getBoundingClientRect();
  if (!tableNode) return [];
  const map = TableMap.get(tableNode);
  const start = hover.tablePos + 1;
  const count = axis === "row" ? map.height : map.width;
  const starts: number[] = [];
  for (let i = 0; i < count; i++) {
    let edge: number | null = null;
    // A cell that starts on this row (or column), in any column (or row).
    const others = axis === "row" ? map.width : map.height;
    for (let j = 0; j < others && edge === null; j++) {
      const [r, c] = axis === "row" ? [i, j] : [j, i];
      const offset = map.map[r * map.width + c] as number;
      const cellRect = map.findCell(offset);
      if ((axis === "row" ? cellRect.top : cellRect.left) !== i) continue;
      const dom = view.nodeDOM(start + offset);
      if (dom instanceof HTMLElement) {
        const r2 = dom.getBoundingClientRect();
        edge = axis === "row" ? r2.top : r2.left;
      }
    }
    starts.push(edge ?? starts[i - 1] ?? (axis === "row" ? box.top : box.left));
  }
  const end = axis === "row" ? box.bottom : box.right;
  return starts.map((s, i) => [s, starts[i + 1] ?? end]);
}

/** Gap closest to the pointer: the number of items whose middle is before it. */
function gapAt(spans: Array<[number, number]>, at: number, first: number): number {
  let gap = 0;
  for (const [a, b] of spans) if (at > (a + b) / 2) gap++;
  return Math.max(first, gap);
}

function makeGrip(axis: Axis): HTMLButtonElement {
  const grip = document.createElement("button");
  grip.type = "button";
  grip.className = "trameo-table-grip";
  grip.dataset.axis = axis;
  grip.hidden = true;
  const label =
    axis === "row"
      ? "Glisser pour déplacer la ligne · cliquer pour la sélectionner"
      : "Glisser pour déplacer la colonne · cliquer pour la sélectionner";
  grip.setAttribute("aria-label", label);
  grip.title = label;
  // The click must not take the focus away from the editor.
  grip.addEventListener("mousedown", (event) => event.preventDefault());
  return grip;
}

export const TableMove = Extension.create({
  name: "trameoTableMove",
  addProseMirrorPlugins() {
    const editor = this.editor;
    return [
      new Plugin({
        key: new PluginKey("trameoTableMove"),
        view: (view) => {
          const container =
            (view.dom.closest(".trameo-editor") as HTMLElement | null) ?? view.dom.parentElement;
          if (!container) return {};
          const grips = { row: makeGrip("row"), column: makeGrip("column") };
          const line = document.createElement("div");
          line.className = "trameo-table-drop";
          line.hidden = true;
          container.append(grips.row, grips.column, line);
          let hover: Hover | null = null;
          let drag: Drag | null = null;

          const hide = () => {
            if (drag) return;
            grips.row.hidden = true;
            grips.column.hidden = true;
          };

          const place = (current: Hover) => {
            const box = container.getBoundingClientRect();
            const tableNode = view.state.doc.nodeAt(current.tablePos);
            if (!tableNode) return hide();
            const t = current.table.getBoundingClientRect();
            const rows = edges(view, current, "row");
            const columns = edges(view, current, "column");
            const row = rows[current.row];
            const column = columns[current.column];
            const showRow = !!row && current.row >= firstMovable(tableNode, "row");
            const showColumn = !!column && current.column >= firstMovable(tableNode, "column");
            if (row) {
              Object.assign(grips.row.style, {
                left: `${t.left - box.left - GRIP_SHORT / 2}px`,
                top: `${(row[0] + row[1]) / 2 - box.top - GRIP_LONG / 2}px`,
                width: `${GRIP_SHORT}px`,
                height: `${GRIP_LONG}px`,
              });
            }
            if (column) {
              Object.assign(grips.column.style, {
                left: `${(column[0] + column[1]) / 2 - box.left - GRIP_LONG / 2}px`,
                top: `${t.top - box.top - GRIP_SHORT / 2}px`,
                width: `${GRIP_LONG}px`,
                height: `${GRIP_SHORT}px`,
              });
            }
            grips.row.hidden = !showRow;
            grips.column.hidden = !showColumn;
          };

          const onMove = (event: MouseEvent) => {
            if (drag) return;
            if (!editor.isEditable) return hide();
            if (event.target === grips.row || event.target === grips.column) return;
            const current = hoverAt(view, event.target);
            if (!current) return hide();
            hover = current;
            place(current);
          };

          const showLine = (current: Drag) => {
            const box = container.getBoundingClientRect();
            const t = current.hover.table.getBoundingClientRect();
            const spans = edges(view, current.hover, current.axis);
            const last = spans[spans.length - 1];
            const at = spans[current.gap]?.[0] ?? last?.[1];
            if (at === undefined) return;
            const style =
              current.axis === "row"
                ? {
                    left: `${t.left - box.left}px`,
                    top: `${at - box.top - LINE / 2}px`,
                    width: `${t.width}px`,
                    height: `${LINE}px`,
                  }
                : {
                    left: `${at - box.left - LINE / 2}px`,
                    top: `${t.top - box.top}px`,
                    width: `${LINE}px`,
                    height: `${t.height}px`,
                  };
            Object.assign(line.style, style);
            line.hidden = false;
          };

          const onDown = (axis: Axis) => (event: PointerEvent) => {
            if (!hover || !editor.isEditable || event.button !== 0) return;
            const grip = grips[axis];
            grip.setPointerCapture(event.pointerId);
            grips[axis === "row" ? "column" : "row"].hidden = true;
            drag = {
              axis,
              hover,
              from: axis === "row" ? hover.row : hover.column,
              gap: axis === "row" ? hover.row : hover.column,
              moved: false,
              startX: event.clientX,
              startY: event.clientY,
            };
          };

          const onDragMove = (event: PointerEvent) => {
            if (!drag) return;
            if (
              !drag.moved &&
              Math.abs(event.clientX - drag.startX) + Math.abs(event.clientY - drag.startY) < 4
            )
              return;
            drag.moved = true;
            container.classList.add("trameo-table-dragging");
            const tableNode = view.state.doc.nodeAt(drag.hover.tablePos);
            if (!tableNode) return;
            const spans = edges(view, drag.hover, drag.axis);
            drag.gap = gapAt(
              spans,
              drag.axis === "row" ? event.clientY : event.clientX,
              firstMovable(tableNode, drag.axis),
            );
            showLine(drag);
          };

          const finish = (apply: boolean) => {
            const current = drag;
            drag = null;
            line.hidden = true;
            container.classList.remove("trameo-table-dragging");
            if (!current) return;
            const tablePos = tablePosOf(view, current.hover.table) ?? current.hover.tablePos;
            if (!current.moved) {
              if (apply) selectTableItem(editor, tablePos, current.axis, current.from);
            } else if (apply) {
              const to = dropIndex(current.from, current.gap);
              moveTableItem(editor, tablePos, current.axis, current.from, to);
            }
            hide();
          };

          const onUp = () => finish(true);
          const onCancel = () => finish(false);
          const onKey = (event: KeyboardEvent) => {
            if (drag && event.key === "Escape") {
              event.preventDefault();
              finish(false);
            }
          };

          const downs = { row: onDown("row"), column: onDown("column") };
          for (const axis of ["row", "column"] as const) {
            const grip = grips[axis];
            grip.addEventListener("pointerdown", downs[axis]);
            grip.addEventListener("pointermove", onDragMove);
            grip.addEventListener("pointerup", onUp);
            grip.addEventListener("pointercancel", onCancel);
          }
          const page = view.dom.ownerDocument;
          page.addEventListener("mousemove", onMove);
          page.addEventListener("keydown", onKey, true);
          window.addEventListener("scroll", hide, true);

          return {
            update: () => {
              if (!editor.isEditable) hide();
              // The table may have moved or changed: forget the hovered cell.
              else if (!drag && hover && !hover.table.isConnected) {
                hover = null;
                hide();
              }
            },
            destroy: () => {
              page.removeEventListener("mousemove", onMove);
              page.removeEventListener("keydown", onKey, true);
              window.removeEventListener("scroll", hide, true);
              grips.row.remove();
              grips.column.remove();
              line.remove();
            },
          };
        },
      }),
    ];
  },
});
