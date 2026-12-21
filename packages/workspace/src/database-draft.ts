/**
 * A database proposed by the assistant (#278, ADR 0042), written into a new database: its
 * columns with their options and number formats, its rows and their values, and its first
 * view. The description comes checked from the server; values are given by column name and
 * options by name, and every value goes through `normalizeValue` again. Formula columns
 * (#284) get their expression once every column exists, so that their names resolve.
 */
import * as Y from "yjs";
import { createColumn, createDatabase, createRow, databaseRows } from "./database.ts";
import type { FormulaResult } from "./formula.ts";
import {
  addOption,
  isKnownPropertyType,
  isNumberFormat,
  type PropertyValue,
  rawValues,
  readProperties,
  setFormula,
  setNumberFormat,
  setPropertyValue,
} from "./properties.ts";
import { pagesOf, TAG_COLORS, type TagColor } from "./schema.ts";
import { readTree } from "./tree.ts";
import { createView, setViewOption, VIEW_TYPES, type ViewType } from "./views.ts";

export interface DatabaseDraft {
  readonly name: string;
  readonly columns: readonly {
    readonly name: string;
    readonly type: string;
    readonly options?: readonly { readonly name: string; readonly color: string }[];
    readonly format?: string | null;
    readonly formula?: string | null;
  }[];
  readonly rows: readonly {
    readonly title: string;
    readonly values?: { readonly [column: string]: unknown };
  }[];
  readonly view: {
    readonly type: string;
    readonly group?: string | null;
    readonly date?: string | null;
  };
}

/**
 * Fills the database `databaseId` (just created, its document `db` empty). Returns the id of
 * the view to show: a view of the proposed type, or null for the default table.
 */
export function fillDatabase(
  root: Y.Doc,
  db: Y.Doc,
  databaseId: string,
  draft: DatabaseDraft,
): string | null {
  const columns = new Map<string, { id: string; options: Map<string, string> }>();
  db.transact(() => {
    for (const column of draft.columns) {
      if (!isKnownPropertyType(column.type)) continue;
      if (column.type === "formula" && !column.formula?.trim()) continue;
      if (columns.has(column.name.toLowerCase())) continue;
      const id = createColumn(db, column.name, column.type);
      const options = new Map<string, string>();
      for (const option of column.options ?? []) {
        const color = (TAG_COLORS as readonly string[]).includes(option.color)
          ? (option.color as TagColor)
          : undefined;
        options.set(option.name.toLowerCase(), addOption(db, id, option.name, color));
      }
      if (column.type === "number" && isNumberFormat(column.format)) {
        setNumberFormat(db, id, column.format);
      }
      columns.set(column.name.toLowerCase(), { id, options });
    }
    for (const column of draft.columns) {
      const created = columns.get(column.name.toLowerCase());
      if (column.type === "formula" && column.formula && created) {
        setFormula(db, created.id, column.formula.trim());
      }
    }
  });
  for (const row of draft.rows) {
    const id = createRow(root, db, databaseId, { title: row.title });
    db.transact(() => {
      for (const [name, raw] of Object.entries(row.values ?? {})) {
        const column = columns.get(name.toLowerCase());
        if (!column) continue;
        const value = optionIds(raw, column.options);
        if (value !== undefined) setPropertyValue(db, id, column.id, value as PropertyValue);
      }
    });
  }
  const type = draft.view.type as ViewType;
  if (type === "table" || !VIEW_TYPES.includes(type)) return null;
  const view = createView(db, type);
  const key = type === "board" ? "group" : type === "calendar" ? "date" : null;
  const column = key && columns.get((draft.view[key] ?? "").toLowerCase());
  if (key && column) setViewOption(db, view, key, column.id);
  return view;
}

/** Option names become their ids; other values are kept as they are. */
function optionIds(raw: unknown, options: Map<string, string>): unknown {
  if (options.size === 0) return raw;
  const id = (name: unknown) =>
    typeof name === "string" ? options.get(name.toLowerCase()) : undefined;
  if (Array.isArray(raw)) return raw.map(id).filter((v) => v !== undefined);
  return id(raw);
}

/**
 * The results of the formula columns of a proposal, row by row and by column name, as the
 * created database will compute them: the proposal is written into a scratch database.
 */
export function draftFormulas(
  draft: DatabaseDraft,
  today?: string,
): Record<string, FormulaResult>[] {
  if (!draft.columns.some((c) => c.type === "formula")) return draft.rows.map(() => ({}));
  const root = new Y.Doc();
  const db = new Y.Doc();
  const databaseId = createDatabase(root, { title: draft.name });
  fillDatabase(root, db, databaseId, draft);
  const columns = readProperties(db);
  const rows = databaseRows(readTree(root), databaseId);
  const entries = pagesOf(db);
  return rows.map((row) => {
    const entry = entries.get(row.id);
    const values = columns.values(entry instanceof Y.Map ? rawValues(entry) : {}, row, {
      ...(today ? { today } : {}),
    });
    const out: Record<string, FormulaResult> = {};
    for (const [id, result] of columns.formulas(values, row, today ? { today } : {})) {
      const property = columns.properties.find((p) => p.id === id);
      if (property) out[property.name] = result;
    }
    return out;
  });
}
