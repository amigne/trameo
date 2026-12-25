/**
 * Template content of database rows (#347). A database may name one of its templates
 * (`contentTemplate` on its root entry); a row page shows it in a "Template content"
 * block, filled with the row's own values when it is read. Nothing of it is stored in the
 * row: the block is only a marker, its content is rendered again at every display and at
 * every other read (exports, search, assistant). The same rules live in
 * `server/src/trameo/documents/row_template.py`, checked by `row-template-cases.json`.
 *
 * Variables:
 * - `{{Name}}`: the row's name; `{{date}}`: the day it was created (UTC, `YYYY-MM-DD`);
 *   `{{author}}`: who created it. Their names are the same in every language (I18N).
 * - `{{prop:<column>}}`: the value of a column, found by name (case-insensitive). A column
 *   that does not exist leaves the variable as written; it is reported as unknown.
 *
 * Values replace text inside the template's blocks, formatting kept: a value never
 * changes the structure (a code block stays a code block). The simplified template keeps
 * static blocks only: synced blocks, database views and template content blocks are left
 * out, and so is a `{{PARENT}}` paragraph (templates of rows do not inherit here).
 */

import { utcDay } from "./days.ts";
import type { PropertyRecord, PropertyValue } from "./properties.ts";
import { isParentMacroText } from "./template-content.ts";

/** Database entry key: id of the template shown in its rows (#347). */
export const CONTENT_TEMPLATE = "contentTemplate";
/** The block showing a database's template in a row page. */
export const TEMPLATE_CONTENT = "templateContent";

/** Blocks a template of rows cannot show. */
const LEFT_OUT = new Set(["syncedBlock", TEMPLATE_CONTENT, "databaseView"]);

/** `{{prop:Column}}`, `{{Name}}`, `{{date}}`, `{{author}}` (case-insensitive). */
const VARIABLE = /\{\{\s*(?:prop:([^{}]*)|(name|date|author)\s*)\}\}/gi;

/** ProseMirror JSON, as stored. */
export interface TemplateNode {
  type?: string;
  attrs?: Record<string, unknown>;
  content?: TemplateNode[];
  marks?: unknown[];
  text?: string;
}

/** What the variables of a row read. */
export interface RowVariables {
  readonly name: string;
  readonly date: string;
  readonly author: string;
  /** Text of each column, by name in lower case. */
  readonly values: ReadonlyMap<string, string>;
}

export interface RenderedRowTemplate {
  /** Blocks to show. */
  readonly content: TemplateNode[];
  /** Variables naming a column that does not exist, as written, without duplicates. */
  readonly unknown: string[];
}

/**
 * Characters the values of a row may add to a template; the variables after that stay as
 * written (same limit in Python).
 */
const MAX_FILLED = 1_000_000;

/** Column names are compared trimmed, inner spaces collapsed, in lower case. */
export function columnKey(name: string): string {
  return name.normalize("NFC").replace(/\s+/g, " ").trim().toLowerCase();
}

function plainText(node: TemplateNode): string {
  if (typeof node.text === "string") return node.text;
  return (node.content ?? []).map(plainText).join("");
}

/** The template's blocks with the row's values in place of the variables. */
export function renderRowTemplate(
  template: TemplateNode | null | undefined,
  row: RowVariables,
): RenderedRowTemplate {
  const unknown = new Set<string>();
  let filledIn = 0;
  const fill = (text: string): string =>
    text.replace(VARIABLE, (whole: string, column: string | undefined, system?: string) => {
      const value =
        system !== undefined
          ? row[system.toLowerCase() as "name" | "date" | "author"]
          : row.values.get(columnKey(column ?? ""));
      if (value === undefined) {
        unknown.add(whole);
        return whole;
      }
      if (filledIn + value.length > MAX_FILLED) return whole;
      filledIn += value.length;
      return value;
    });
  const walk = (node: TemplateNode): TemplateNode | null => {
    if (node.type !== undefined && LEFT_OUT.has(node.type)) return null;
    if (typeof node.text === "string") {
      const text = fill(node.text);
      // ProseMirror has no empty text node.
      return text === "" ? null : { ...node, text };
    }
    if (!node.content) return { ...node };
    const content = node.content.map(walk).filter((child): child is TemplateNode => !!child);
    const out: TemplateNode = { ...node };
    if (content.length > 0) out.content = content;
    else delete out.content;
    return out;
  };
  const content: TemplateNode[] = [];
  for (const block of template?.content ?? []) {
    if (block.type === "paragraph" && isParentMacroText(plainText(block))) continue;
    const done = walk(block);
    if (done) content.push(done);
  }
  return { content, unknown: [...unknown] };
}

/** A day in UTC, `YYYY-MM-DD`; "" when unknown. */
export function dayText(ms: number | null | undefined): string {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms <= 0) return "";
  return utcDay(new Date(ms));
}

/** `2026-12-13`, or `2026-12-13 14:30 UTC` for a time. */
function dateText(value: string): string {
  const time = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(value);
  return time ? `${time[1]} ${time[2]} UTC` : value;
}

function numberText(value: number): string {
  return Number.isFinite(value) ? String(value) : "";
}

/** How a value reads people's names and pages' titles. */
export interface ValueNames {
  readonly person: (id: string) => string;
  /** Title of a page; null for a page that is not known (left out). */
  readonly page: (id: string) => string | null;
}

/** Text of a column's value in a rendered template (the same on every device). */
export function templateValueText(
  property: Pick<PropertyRecord, "type" | "options">,
  value: PropertyValue | undefined,
  names: ValueNames,
): string {
  if (value === undefined || value === null) return "";
  if (typeof value === "boolean") return value ? "✓" : "✗";
  if (typeof value === "number") return numberText(value);
  if (typeof value === "string") {
    if (property.type === "select") {
      return property.options.find((o) => o.id === value)?.name ?? "";
    }
    return value;
  }
  if (Array.isArray(value)) {
    const items = value as readonly unknown[];
    const texts = items.map((item): string | null => {
      if (typeof item === "object" && item !== null) {
        const name = (item as { name?: unknown }).name;
        return typeof name === "string" ? name : null;
      }
      if (typeof item !== "string") return null;
      switch (property.type) {
        case "multiSelect":
          return property.options.find((o) => o.id === item)?.name ?? null;
        case "person":
        case "createdBy":
        case "editedBy":
          return names.person(item);
        case "relation":
          return names.page(item);
        default:
          return item;
      }
    });
    return texts.filter((text): text is string => text !== null && text !== "").join(", ");
  }
  const range = value as { start?: unknown; end?: unknown };
  if (typeof range.start !== "string") return "";
  const start = dateText(range.start);
  return typeof range.end === "string" ? `${start} → ${dateText(range.end)}` : start;
}

/** The variables of a row, from its values (`PropertySnapshot.values`). */
export function rowVariables(
  row: {
    readonly title: string;
    readonly createdAt: number | null;
    readonly createdBy: string | null;
  },
  columns: readonly PropertyRecord[],
  values: ReadonlyMap<string, PropertyValue>,
  names: ValueNames,
): RowVariables {
  const texts = new Map<string, string>();
  for (const column of columns) {
    const key = columnKey(column.name);
    if (!texts.has(key)) texts.set(key, templateValueText(column, values.get(column.id), names));
  }
  return {
    name: row.title.trim(),
    date: dayText(row.createdAt),
    author: row.createdBy ? names.person(row.createdBy) : "",
    values: texts,
  };
}

/**
 * A template's text with `{{prop:<from>}}` renamed `{{prop:<to>}}` (a column renamed);
 * null when nothing changes.
 */
export function renameColumnText(text: string, from: string, to: string): string | null {
  const wanted = columnKey(from);
  let changed = false;
  const out = text.replace(VARIABLE, (whole: string, column: string | undefined) => {
    if (column === undefined || columnKey(column) !== wanted) return whole;
    changed = true;
    return `{{prop:${to}}}`;
  });
  return changed ? out : null;
}
