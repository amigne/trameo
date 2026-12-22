/**
 * Who created and last changed each item (#17, ADR 0022), written on its root entry
 * (`createdBy`, `editedAt`, `editedBy`) by the device making the change.
 *
 * - An entry added by a local transaction gets `createdBy` (when it has none).
 * - A local change of an entry (title, icon, properties, tags…; not its place in the tree
 *   nor the trash), of the content document of a page, or of a row's values in its database
 *   document marks the item edited, at most once a minute per account and item: typing
 *   does not rewrite the root document on every key.
 *
 * A change inside a synced content (ADR 0028, #36) stamps the content's own entry in the
 * `synced` map; the pages that show it are not marked edited (their own content did not
 * change, and one edit would otherwise move every place in "recently changed" lists).
 *
 * Only local transactions count: updates received from the server or loaded from the local
 * copy are applied with `local = false`.
 */
import * as Y from "yjs";
import { pagesOf } from "./schema.ts";
import { syncedOf } from "./synced.ts";

/** Origin of the stamps themselves, never counted as an edit. */
export const STAMP_ORIGIN = Symbol("trameo-stamp");
/** A new stamp only when the last one is older (or by another account). */
export const STAMP_INTERVAL_MS = 60_000;

/** Entry keys whose change is not an edit of the item. */
const NOT_AN_EDIT = new Set([
  "order",
  "parent",
  "trashedAt",
  "eraseAt",
  "createdBy",
  "editedAt",
  "editedBy",
]);

// Internals of Yjs types used to find the entry a nested change belongs to.
interface Linked {
  _item: {
    parent: unknown;
    parentSub: string | null;
    id: { client: number; clock: number };
  } | null;
}

/** Entries of `doc`'s `pages` map a transaction added, and those it changed otherwise. */
export function changedEntries(
  doc: Y.Doc,
  transaction: Y.Transaction,
): { created: Set<string>; edited: Set<string> } {
  const pages = pagesOf(doc);
  const created = new Set<string>();
  const edited = new Set<string>();
  for (const [type, keys] of transaction.changed) {
    if (type === (pages as unknown)) {
      for (const key of keys) {
        const entry = key === null ? undefined : pages.get(key);
        if (!(entry instanceof Y.Map) || key === null) continue; // deleted
        const item = (entry as unknown as Linked)._item;
        const before = item ? (transaction.beforeState.get(item.id.client) ?? 0) : 0;
        if (item && item.id.clock >= before) created.add(key);
        else edited.add(key);
      }
      continue;
    }
    // Walk up to the entry holding the change.
    let current = type as unknown as Linked;
    let direct = true;
    while (current._item && current._item.parent !== pages) {
      current = current._item.parent as Linked;
      direct = false;
    }
    const key = current._item?.parentSub;
    if (!key || current._item?.parent !== pages) continue;
    if (direct && [...keys].every((k) => k !== null && NOT_AN_EDIT.has(k))) continue;
    edited.add(key);
  }
  for (const key of created) edited.delete(key);
  return { created, edited };
}

/** The root entry of an item, or of a synced content (#36). */
function entryOf(root: Y.Doc, id: string): Y.Map<unknown> | null {
  const entry = pagesOf(root).get(id) ?? syncedOf(root).get(id);
  return entry instanceof Y.Map ? entry : null;
}

/**
 * Records a local change on the root document: `created` items get `createdBy`, `edited`
 * items `editedAt` / `editedBy` (unless stamped by the same account less than a minute ago).
 */
export function stampItems(
  root: Y.Doc,
  user: string,
  created: Iterable<string>,
  edited: Iterable<string>,
  now = Date.now(),
): void {
  const writes: Array<() => void> = [];
  for (const id of created) {
    const entry = entryOf(root, id);
    if (entry && typeof entry.get("createdBy") !== "string") {
      writes.push(() => entry.set("createdBy", user));
    }
  }
  for (const id of edited) {
    const entry = entryOf(root, id);
    if (!entry) continue;
    const at = entry.get("editedAt");
    if (
      entry.get("editedBy") === user &&
      typeof at === "number" &&
      now - at < STAMP_INTERVAL_MS &&
      now >= at
    ) {
      continue;
    }
    writes.push(() => {
      entry.set("editedAt", now);
      entry.set("editedBy", user);
    });
  }
  if (writes.length === 0) return;
  root.transact(() => {
    for (const write of writes) write();
  }, STAMP_ORIGIN);
}

/**
 * Stamps what a local transaction of `doc` changed. `doc` is the root document of the
 * workspace, or another document of it: a page content (its id is the page id) or a database
 * (its rows' values are in its `pages` map).
 */
export function stampTransaction(
  root: Y.Doc,
  user: string,
  docId: string,
  doc: Y.Doc,
  transaction: Y.Transaction,
  now = Date.now(),
): void {
  if (!transaction.local || transaction.origin === STAMP_ORIGIN) return;
  if (transaction.changed.size === 0) return;
  if (doc === root) {
    const { created, edited } = changedEntries(root, transaction);
    stampItems(root, user, created, edited, now);
    return;
  }
  const edited = new Set<string>([docId]);
  // A database document: the rows whose values changed.
  const rows = changedEntries(doc, transaction);
  for (const id of rows.created) edited.add(id);
  for (const id of rows.edited) edited.add(id);
  stampItems(root, user, [], edited, now);
}
