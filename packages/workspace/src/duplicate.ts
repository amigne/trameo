/**
 * Duplicating a page or a database (#44). The copy goes right after the original, titled
 * "<title> (copy)". Three steps, each in its own document:
 *
 * 1. `duplicateItem` writes the root entries: the item (and with `withChildren`, its
 *    subpages; for a database, its rows) under new ids, attributes copied (properties,
 *    tags, icon, cover, description, width…). What says who made it, when, or where it
 *    belongs elsewhere is not copied: dates and authors, journal day, lock, trash. A
 *    database always takes its row templates along.
 * 2. `copyPageContent` copies the blocks of each page. Files are shared (blocks keep their
 *    `fileId`), synced blocks keep their synced id, and references to copied items (a link
 *    to a subpage, the database of an inline view) point to their copies.
 * 3. `copyDatabaseDocument` copies the columns, the views and the values of the copied rows.
 *    A row duplicated alone gets its values in the same database document.
 */
import { generateKeyBetween } from "fractional-indexing";
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";
import { DATABASE_KIND } from "./database.ts";
import { t } from "./i18n.ts";
import { orderAt } from "./ops.ts";
import { PROPERTIES } from "./properties.ts";
import { CONTENT_TEMPLATE } from "./row-template.ts";
import { DEFAULT_TEMPLATE, META, type PageEntry, pagesOf, TEMPLATE_PARENT } from "./schema.ts";
import { readTree, type TreeSnapshot } from "./tree.ts";
import { VIEWS } from "./views.ts";

/** Root entry keys never copied: set anew, or proper to the original. */
const NOT_COPIED = new Set([
  "parent",
  "order",
  "title",
  "trashedAt",
  "eraseAt",
  "createdAt",
  "createdBy",
  "editedAt",
  "editedBy",
  "locked",
  "reviewAt",
  "reviewEvery",
  "reviewOwner",
  "journal",
  "journalHome",
]);

/** Items that can be duplicated. */
export function canDuplicate(tree: TreeSnapshot, id: string): boolean {
  const kind = tree.get(id)?.kind;
  return (kind === "page" || kind === DATABASE_KIND) && !tree.isInTrash(id);
}

export interface Duplication {
  /** Id of the copy of the item. */
  readonly id: string;
  /** Original id → id of its copy, the item included. */
  readonly copies: ReadonlyMap<string, string>;
  /** Originals whose content document is to copy (pages, rows, templates). */
  readonly pages: readonly string[];
  /** Original databases whose document is to copy. */
  readonly databases: readonly string[];
  /**
   * The database the item is a row (or row template) of, or null: the values of the copy
   * are copied within its document (`copyDatabaseDocument` from it into itself).
   */
  readonly rowOf: string | null;
}

export interface DuplicateOptions {
  /** Subpages too; for a database, its rows. */
  readonly withChildren?: boolean;
}

function copyValue(value: unknown): unknown {
  if (value instanceof Y.AbstractType) return value.clone();
  return value !== null && typeof value === "object" ? structuredClone(value) : value;
}

/** Writes the root entries of the copy (step 1). Throws on an item that cannot be copied. */
export function duplicateItem(
  root: Y.Doc,
  id: string,
  options: DuplicateOptions = {},
): Duplication {
  const tree = readTree(root);
  const original = tree.get(id);
  if (!original || !canDuplicate(tree, id)) throw new Error(`cannot duplicate: ${id}`);

  // The items copied, parents before children.
  const items: string[] = [];
  const collect = (itemId: string, withChildren: boolean) => {
    items.push(itemId);
    const record = tree.get(itemId);
    if (record?.kind === DATABASE_KIND) {
      for (const template of tree.rowTemplates(itemId)) items.push(template.id);
    }
    if (!withChildren) return;
    for (const child of tree.children(itemId)) {
      if (child.kind === "page" || child.kind === DATABASE_KIND || child.kind === "folder") {
        collect(child.id, true);
      }
    }
  };
  collect(id, options.withChildren ?? false);

  const copies = new Map(items.map((itemId) => [itemId, uuidv4()]));
  const remap = (value: unknown) =>
    typeof value === "string" ? (copies.get(value) ?? value) : value;

  // Right after the original among its siblings (a template: after it, by its key).
  const siblings = tree.children(original.parent);
  const at = siblings.findIndex((page) => page.id === id);
  let order: string;
  try {
    order = at >= 0 ? orderAt(siblings, at + 1) : generateKeyBetween(original.order, null);
  } catch {
    order = orderAt(siblings, siblings.length);
  }

  const pages = pagesOf(root);
  const now = Date.now();
  root.transact(() => {
    for (const itemId of items) {
      const from = pages.get(itemId);
      if (!(from instanceof Y.Map)) continue;
      const record = tree.get(itemId);
      const to: PageEntry = new Y.Map();
      for (const [key, value] of from.entries()) {
        if (NOT_COPIED.has(key)) continue;
        if (key === DEFAULT_TEMPLATE || key === TEMPLATE_PARENT || key === CONTENT_TEMPLATE) {
          // A row template of a copied database: its copy. Another template stays shared,
          // unless it belonged to a database left out.
          const mapped = remap(value);
          if (mapped === value && tree.get(String(value))?.parent === itemId) continue;
          to.set(key, mapped);
          continue;
        }
        to.set(key, copyValue(value));
      }
      const top = itemId === id;
      const title = record?.title ?? "";
      to.set("parent", top ? original.parent : remap(record?.parent ?? null));
      to.set("order", top ? order : (record?.order ?? order));
      to.set("title", new Y.Text(top && title ? t("{{name}} (copy)", { name: title }) : title));
      to.set("trashedAt", null);
      to.set("createdAt", now);
      pages.set(copies.get(itemId) as string, to);
    }
  });

  return {
    id: copies.get(id) as string,
    copies,
    pages: items.filter((itemId) => tree.get(itemId)?.kind === "page"),
    databases: items.filter((itemId) => tree.get(itemId)?.kind === DATABASE_KIND),
    rowOf:
      original.parent !== null && tree.get(original.parent)?.kind === DATABASE_KIND
        ? original.parent
        : null,
  };
}

/** Attributes holding the id of an item (a page link, the database of an inline view). */
const ID_ATTRIBUTES = ["pageId", "databaseId"];

function remapIds(node: Y.XmlElement, copies: ReadonlyMap<string, string>): void {
  for (const name of ID_ATTRIBUTES) {
    const value = node.getAttribute(name);
    const mapped = typeof value === "string" ? copies.get(value) : undefined;
    if (mapped) node.setAttribute(name, mapped);
  }
  for (const child of node.toArray()) {
    if (child instanceof Y.XmlElement) remapIds(child, copies);
    else if (child instanceof Y.XmlText) remapText(child, copies);
  }
}

/** Marks of a text holding an item id, and embedded nodes, remapped like elements. */
function remapText(text: Y.XmlText, copies: ReadonlyMap<string, string>): void {
  let offset = 0;
  for (const op of text.toDelta() as Array<{ insert: unknown; attributes?: object }>) {
    const length = typeof op.insert === "string" ? op.insert.length : 1;
    if (op.insert instanceof Y.XmlElement) remapIds(op.insert, copies);
    if (op.attributes) {
      const changed: Record<string, unknown> = {};
      for (const [mark, attrs] of Object.entries(op.attributes)) {
        if (attrs === null || typeof attrs !== "object") continue;
        const next = { ...(attrs as Record<string, unknown>) };
        let touched = false;
        for (const name of ID_ATTRIBUTES) {
          const mapped = typeof next[name] === "string" ? copies.get(next[name]) : undefined;
          if (mapped) {
            next[name] = mapped;
            touched = true;
          }
        }
        if (touched) changed[mark] = next;
      }
      if (Object.keys(changed).length > 0) text.format(offset, length, changed);
    }
    offset += length;
  }
}

/**
 * Copies the blocks of a page into its copy (step 2), only while the copy is still empty.
 * `field` is the fragment of the content.
 */
export function copyPageContent(
  from: Y.Doc,
  to: Y.Doc,
  copies: ReadonlyMap<string, string>,
  field = "content",
): void {
  const target = to.getXmlFragment(field);
  if (target.length > 0) return;
  const blocks = from
    .getXmlFragment(field)
    .toArray()
    .filter((node) => node instanceof Y.XmlElement || node instanceof Y.XmlText)
    .map((node) => (node as Y.XmlElement | Y.XmlText).clone());
  if (blocks.length === 0) return;
  to.transact(() => {
    target.insert(0, blocks);
    for (const node of target.toArray()) {
      if (node instanceof Y.XmlElement) remapIds(node, copies);
      else if (node instanceof Y.XmlText) remapText(node, copies);
    }
  });
}

/**
 * Copies a database document into the copy's (step 3): columns, views, and the values of
 * the rows that were copied (`copies`), under their new ids. `from` and `to` may be the
 * same document: a duplicated row then only gets its values.
 */
export function copyDatabaseDocument(
  from: Y.Doc,
  to: Y.Doc,
  copies: ReadonlyMap<string, string>,
): void {
  to.transact(() => {
    for (const name of [PROPERTIES, VIEWS, META]) {
      const source = from.getMap<unknown>(name);
      const target = to.getMap<unknown>(name);
      for (const [key, value] of source.entries()) {
        if (!target.has(key)) target.set(key, copyValue(value));
      }
    }
    const sourceRows = pagesOf(from);
    const targetRows = pagesOf(to);
    for (const [rowId, values] of sourceRows.entries()) {
      const copy = copies.get(rowId);
      if (copy && values instanceof Y.Map && !targetRows.has(copy)) {
        targetRows.set(copy, values.clone());
      }
    }
  });
}
