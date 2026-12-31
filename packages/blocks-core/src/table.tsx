/**
 * Table (ADR 0009): cells that hold blocks, optional header, resizable columns, merged
 * cells and background color by name.
 */
import type { Editor } from "@tiptap/core";
import { Table, TableCell, TableHeader, TableRow } from "@tiptap/extension-table";
import type {
  BlockDefinition,
  BlockNode,
  MarkdownContext,
  ToolbarItem,
  ToolbarPanelProps,
} from "@trameo/editor";
import {
  BetweenHorizontalEnd,
  BetweenHorizontalStart,
  BetweenVerticalEnd,
  BetweenVerticalStart,
  Columns2,
  PaintBucket,
  PanelTop,
  Rows2,
  TableCellsMerge,
  Table as TableIcon,
  Trash2,
} from "lucide-react";
import { COLOR_NAMES, COLORS } from "./colors.tsx";
import { msg, t } from "./i18n.ts";
import { TableEdges } from "./table-edges.ts";
import { TableMove } from "./table-move.ts";

function colorAttr(value: unknown): string | null {
  return typeof value === "string" && /^[a-z][a-z0-9-]{0,31}$/.test(value) ? value : null;
}

/** Background color of a cell (a name, like the other colors). */
const background = {
  background: {
    default: null,
    parseHTML: (element: HTMLElement) => colorAttr(element.getAttribute("data-background")),
    renderHTML: (attributes: Record<string, unknown>) =>
      colorAttr(attributes.background) ? { "data-background": attributes.background } : {},
  },
};

const TrameoTableCell = TableCell.extend({
  addAttributes() {
    return { ...this.parent?.(), ...background };
  },
});

const TrameoTableHeader = TableHeader.extend({
  addAttributes() {
    return { ...this.parent?.(), ...background };
  },
});

function span(node: BlockNode): number {
  const value = node.attrs?.colspan;
  return typeof value === "number" && Number.isInteger(value) && value > 1
    ? Math.min(value, 1000)
    : 1;
}

/**
 * Cells a table is written with at most, those added for merged cells and short rows
 * included (same limit in Python). A larger one is written without them.
 */
const MAX_TABLE_CELLS = 100_000;

/** Content of a cell on a single line: blocks and line breaks become `<br>`. */
function cellMarkdown(cell: BlockNode, ctx: MarkdownContext): string {
  return ctx
    .blocks(cell.content, "\n")
    .replace(/\|/g, "\\|")
    .replace(/\\\n/g, "<br>")
    .replace(/\n/g, "<br>");
}

function rowCells(row: BlockNode, ctx: MarkdownContext, width: number, fill: boolean): string[] {
  const cells: string[] = [];
  for (const cell of row.content ?? []) {
    cells.push(cellMarkdown(cell, ctx));
    if (!fill) continue;
    for (let i = 1; i < span(cell); i++) cells.push("");
  }
  while (fill && cells.length < width) cells.push("");
  return cells;
}

function line(cells: readonly string[]): string {
  return `| ${cells.join(" | ")} |`;
}

/** Table in GitHub's format; without a header row, an empty row takes its place. */
function tableMarkdown(node: BlockNode, ctx: MarkdownContext): string {
  const rows = (node.content ?? []).filter((row) => row.type === "tableRow");
  if (rows.length === 0) return "";
  const widest = (size: (row: BlockNode) => number) =>
    rows.reduce((most, row) => Math.max(most, size(row)), 1);
  let width = widest((row) => (row.content ?? []).reduce((sum, cell) => sum + span(cell), 0));
  const fill = width * rows.length <= MAX_TABLE_CELLS;
  if (!fill) width = widest((row) => row.content?.length ?? 0);
  const first = rows[0] as BlockNode;
  const hasHeader =
    (first.content ?? []).length > 0 &&
    (first.content ?? []).every((cell) => cell.type === "tableHeader");
  const body = hasHeader ? rows.slice(1) : rows;
  const head = hasHeader ? rowCells(first, ctx, width, fill) : [];
  while (head.length < width) head.push("");
  return [
    line(head),
    line(Array<string>(width).fill("---")),
    ...body.map((row) => line(rowCells(row, ctx, width, fill))),
  ].join("\n");
}

function CellColorPanel({ editor, close }: ToolbarPanelProps) {
  const current = colorAttr(
    editor.getAttributes("tableCell").background ?? editor.getAttributes("tableHeader").background,
  );
  return (
    <div className="trameo-colors" role="dialog" aria-label={t("Cell color")}>
      <fieldset className="trameo-colors-group">
        <legend>{t("Cell background")}</legend>
        <div className="trameo-colors-row">
          {[null, ...COLOR_NAMES].map((color) => {
            const name = color === null ? t("Default") : COLORS[color];
            return (
              <button
                key={color ?? "default"}
                type="button"
                className="trameo-color-swatch"
                data-kind="background"
                data-color={color ?? "default"}
                aria-label={t("Background: {{color}}", { color: name })}
                aria-pressed={current === color}
                title={name}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => {
                  editor.chain().focus().setCellAttribute("background", color).run();
                  close();
                }}
              />
            );
          })}
        </div>
      </fieldset>
    </div>
  );
}

function item(
  id: string,
  title: string,
  icon: ToolbarItem["icon"],
  run: (editor: Editor) => void,
  isActive: (editor: Editor) => boolean = () => false,
): ToolbarItem {
  return { id, title, icon, run, isActive };
}

const tableTools: readonly ToolbarItem[] = [
  item("table-row-before", msg("Insert a row above"), BetweenHorizontalStart, (e) =>
    e.chain().focus().addRowBefore().run(),
  ),
  item("table-row-after", msg("Insert a row below"), BetweenHorizontalEnd, (e) =>
    e.chain().focus().addRowAfter().run(),
  ),
  item("table-column-before", msg("Insert a column on the left"), BetweenVerticalStart, (e) =>
    e.chain().focus().addColumnBefore().run(),
  ),
  item("table-column-after", msg("Insert a column on the right"), BetweenVerticalEnd, (e) =>
    e.chain().focus().addColumnAfter().run(),
  ),
  item("table-row-delete", msg("Delete the row"), Rows2, (e) =>
    e.chain().focus().deleteRow().run(),
  ),
  item("table-column-delete", msg("Delete the column"), Columns2, (e) =>
    e.chain().focus().deleteColumn().run(),
  ),
  item(
    "table-header-row",
    msg("Header row"),
    PanelTop,
    (e) => e.chain().focus().toggleHeaderRow().run(),
    (e) => {
      const { $from } = e.state.selection;
      for (let depth = $from.depth; depth > 0; depth--) {
        const node = $from.node(depth);
        if (node.type.name === "table")
          return node.firstChild?.firstChild?.type.name === "tableHeader";
      }
      return false;
    },
  ),
  item("table-merge", msg("Merge or split the cells"), TableCellsMerge, (e) =>
    e.chain().focus().mergeOrSplit().run(),
  ),
  {
    id: "table-color",
    title: msg("Cell color"),
    icon: PaintBucket,
    isActive: () => false,
    run: () => {},
    panel: CellColorPanel,
  },
  item("table-delete", msg("Delete the table"), Trash2, (e) =>
    e.chain().focus().deleteTable().run(),
  ),
];

const table: BlockDefinition = {
  type: "table",
  version: 1,
  extensions: [
    Table.configure({
      resizable: true,
      allowTableNodeSelection: true,
      HTMLAttributes: { class: "trameo-table" },
    }),
    TableEdges,
    TableMove,
  ],
  toMarkdown: tableMarkdown,
  contextToolbar: { label: msg("Table"), items: tableTools },
  slash: [
    {
      id: "table",
      command: "table",
      title: msg("Table"),
      description: msg("Rows and columns"),
      keywords: [msg("table"), msg("grid"), msg("columns")],
      icon: TableIcon,
      group: msg("Other blocks"),
      run: (editor, range) =>
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertTable({ rows: 3, cols: 3, withHeaderRow: true })
          .run(),
    },
  ],
};

export const tableBlocks: readonly BlockDefinition[] = [
  table,
  { type: "tableRow", version: 1, extensions: [TableRow] },
  { type: "tableHeader", version: 1, extensions: [TrameoTableHeader] },
  { type: "tableCell", version: 1, extensions: [TrameoTableCell] },
];
