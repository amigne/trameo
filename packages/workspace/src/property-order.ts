/**
 * The order of the properties in one page (#396, amendment of ADR 0017): `propOrder` on
 * the page's entry of the root document, a list of property ids. A page without it shows
 * its properties in the order of the workspace (a row: of the columns of its database).
 * The list is one atomic value: of two changes at the same time, the last one is kept.
 *
 * For a row too it lives on the entry of its page, not with its values: it is a matter of
 * display, like the width.
 */
import * as Y from "yjs";
import { MAX_PROPERTIES, PROP_PREFIX } from "./properties.ts";
import { type PageEntry, PROPERTY_ORDER, pagesOf } from "./schema.ts";

/** The order written on an entry: the ids it holds, once each; [] when it has none. */
export function readPropertyOrder(value: unknown): readonly string[] {
  if (!Array.isArray(value)) return [];
  const ids = value.filter((id): id is string => typeof id === "string");
  return [...new Set(ids)].slice(0, MAX_PROPERTIES);
}

/**
 * `items` in the order of a page: those it names first, then the others as they come (a
 * property added since goes at the end).
 */
export function inPageOrder<T extends { readonly id: string }>(
  items: readonly T[],
  order: readonly string[],
): readonly T[] {
  if (order.length === 0) return items;
  const place = new Map(order.map((id, index) => [id, index]));
  const known = items.filter((item) => place.has(item.id));
  if (known.length === 0) return items;
  known.sort((a, b) => (place.get(a.id) ?? 0) - (place.get(b.id) ?? 0));
  return [...known, ...items.filter((item) => !place.has(item.id))];
}

function entryOf(doc: Y.Doc, pageId: string): PageEntry {
  const entry = pagesOf(doc).get(pageId);
  if (!(entry instanceof Y.Map)) throw new Error(`unknown page: ${pageId}`);
  return entry;
}

/** Gives a page its own order, or with null the order of the workspace again. */
export function setPropertyOrder(root: Y.Doc, pageId: string, order: readonly string[] | null) {
  const entry = entryOf(root, pageId);
  root.transact(() => {
    if (order === null) entry.delete(PROPERTY_ORDER);
    else entry.set(PROPERTY_ORDER, [...readPropertyOrder([...order])]);
  });
}

/**
 * Order once `id` is put right before `target`, or right after it: of all the properties
 * of the page, those not shown included.
 */
export function placed(
  order: readonly string[],
  id: string,
  target: string,
  after: boolean,
): readonly string[] {
  const others = order.filter((other) => other !== id);
  const at = others.indexOf(target);
  if (at < 0 || others.length === order.length) return order;
  others.splice(after ? at + 1 : at, 0, id);
  return others;
}

/** Copies the order of an entry onto another, if it has one. */
export function copyPropertyOrder(from: PageEntry, to: PageEntry): boolean {
  const order = readPropertyOrder(from.get(PROPERTY_ORDER));
  if (order.length === 0) return false;
  to.set(PROPERTY_ORDER, [...order]);
  return true;
}

/** Whether an entry carries properties, or an order of its own. */
export function hasProperties(entry: PageEntry): boolean {
  return entry.has(PROPERTY_ORDER) || [...entry.keys()].some((key) => key.startsWith(PROP_PREFIX));
}
