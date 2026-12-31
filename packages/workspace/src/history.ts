/**
 * Restoring a past version of an item (#87, ADR 0035): its entry (title, icon, cover,
 * description, width, other titles, tags, property values and their order) is written back as an
 * ordinary change, so the restore itself stays in the history. Its place in the tree, the
 * trash, its stamps and settings are left as they are now.
 */
import * as Y from "yjs";
import { pagesOf } from "./schema.ts";

const RESTORED = new Set([
  "title",
  "icon",
  "cover",
  "description",
  "width",
  "aliases",
  "propOrder",
]);

/** Whether a field of an entry comes back with a version. */
export function isRestoredField(key: string): boolean {
  return RESTORED.has(key) || key.startsWith("tag:") || key.startsWith("prop:");
}

function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/**
 * Writes the restored fields of `values` (the entry as it was) into the entry of `id` in
 * `doc`: changed values are set, values the version did not have are removed. Nothing if
 * the item no longer has an entry here. Returns whether anything changed.
 */
export function restoreEntry(doc: Y.Doc, id: string, values: Record<string, unknown>): boolean {
  const entry = pagesOf(doc).get(id);
  if (!(entry instanceof Y.Map)) return false;
  let changed = false;
  doc.transact(() => {
    for (const key of [...entry.keys()]) {
      if (isRestoredField(key) && key !== "title" && !(key in values)) {
        entry.delete(key);
        changed = true;
      }
    }
    for (const [key, value] of Object.entries(values)) {
      if (!isRestoredField(key)) continue;
      const current = entry.get(key);
      if (key === "title") {
        const text = typeof value === "string" ? value : "";
        if (current instanceof Y.Text) {
          if (current.toString() !== text) {
            current.delete(0, current.length);
            current.insert(0, text);
            changed = true;
          }
        } else {
          entry.set("title", new Y.Text(text));
          changed = true;
        }
        continue;
      }
      if (current instanceof Y.AbstractType ? same(current.toJSON(), value) : same(current, value))
        continue;
      entry.set(key, value as never);
      changed = true;
    }
  });
  return changed;
}
