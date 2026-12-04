/**
 * Tableau (ADR 0009) : cellules qui contiennent des blocs, en-tête facultatif, colonnes
 * redimensionnables, fusion de cellules et couleur de fond par nom.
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
import { TableEdges } from "./table-edges.ts";
import { TableMove } from "./table-move.ts";

function colorAttr(value: unknown): string | null {
  return typeof value === "string" && /^[a-z][a-z0-9-]{0,31}$/.test(value) ? value : null;
}

/** Couleur de fond d'une cellule (nom, comme les autres couleurs). */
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

/** Contenu d'une cellule sur une seule ligne : blocs et sauts de ligne deviennent `<br>`. */
function cellMarkdown(cell: BlockNode, ctx: MarkdownContext): string {
  return ctx
    .blocks(cell.content, "\n")
    .replace(/\|/g, "\\|")
    .replace(/\\\n/g, "<br>")
    .replace(/\n/g, "<br>");
}

function rowCells(row: BlockNode, ctx: MarkdownContext, width: number): string[] {
  const cells: string[] = [];
  for (const cell of row.content ?? []) {
    cells.push(cellMarkdown(cell, ctx));
    for (let i = 1; i < span(cell); i++) cells.push("");
  }
  while (cells.length < width) cells.push("");
  return cells;
}

function line(cells: readonly string[]): string {
  return `| ${cells.join(" | ")} |`;
}

/** Tableau au format de GitHub ; sans ligne d'en-tête, une ligne vide la remplace. */
export function tableMarkdown(node: BlockNode, ctx: MarkdownContext): string {
  const rows = (node.content ?? []).filter((row) => row.type === "tableRow");
  if (rows.length === 0) return "";
  const width = Math.max(
    1,
    ...rows.map((row) => (row.content ?? []).reduce((sum, cell) => sum + span(cell), 0)),
  );
  const first = rows[0] as BlockNode;
  const hasHeader =
    (first.content ?? []).length > 0 &&
    (first.content ?? []).every((cell) => cell.type === "tableHeader");
  const body = hasHeader ? rows.slice(1) : rows;
  const head = hasHeader ? rowCells(first, ctx, width) : Array<string>(width).fill("");
  return [
    line(head),
    line(Array<string>(width).fill("---")),
    ...body.map((row) => line(rowCells(row, ctx, width))),
  ].join("\n");
}

function CellColorPanel({ editor, close }: ToolbarPanelProps) {
  const current = colorAttr(
    editor.getAttributes("tableCell").background ?? editor.getAttributes("tableHeader").background,
  );
  return (
    <div className="trameo-colors" role="dialog" aria-label="Couleur des cellules">
      <fieldset className="trameo-colors-group">
        <legend>Fond des cellules</legend>
        <div className="trameo-colors-row">
          {[null, ...COLOR_NAMES].map((color) => {
            const name = color === null ? "Par défaut" : COLORS[color];
            return (
              <button
                key={color ?? "default"}
                type="button"
                className="trameo-color-swatch"
                data-kind="background"
                data-color={color ?? "default"}
                aria-label={`Fond : ${name}`}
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
  item("table-row-before", "Insérer une ligne au-dessus", BetweenHorizontalStart, (e) =>
    e.chain().focus().addRowBefore().run(),
  ),
  item("table-row-after", "Insérer une ligne en dessous", BetweenHorizontalEnd, (e) =>
    e.chain().focus().addRowAfter().run(),
  ),
  item("table-column-before", "Insérer une colonne à gauche", BetweenVerticalStart, (e) =>
    e.chain().focus().addColumnBefore().run(),
  ),
  item("table-column-after", "Insérer une colonne à droite", BetweenVerticalEnd, (e) =>
    e.chain().focus().addColumnAfter().run(),
  ),
  item("table-row-delete", "Supprimer la ligne", Rows2, (e) => e.chain().focus().deleteRow().run()),
  item("table-column-delete", "Supprimer la colonne", Columns2, (e) =>
    e.chain().focus().deleteColumn().run(),
  ),
  item(
    "table-header-row",
    "Ligne d'en-tête",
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
  item("table-merge", "Fusionner ou séparer les cellules", TableCellsMerge, (e) =>
    e.chain().focus().mergeOrSplit().run(),
  ),
  {
    id: "table-color",
    title: "Couleur des cellules",
    icon: PaintBucket,
    isActive: () => false,
    run: () => {},
    panel: CellColorPanel,
  },
  item("table-delete", "Supprimer le tableau", Trash2, (e) =>
    e.chain().focus().deleteTable().run(),
  ),
];

export const table: BlockDefinition = {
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
  contextToolbar: { label: "Tableau", items: tableTools },
  slash: [
    {
      id: "table",
      command: "table",
      title: "Tableau",
      description: "Lignes et colonnes",
      keywords: ["tableau", "table", "grille", "colonnes"],
      icon: TableIcon,
      group: "Autres blocs",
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
