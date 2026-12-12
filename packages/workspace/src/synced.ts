/**
 * Synced blocks (ADR 0028): contents shown by `syncedBlock` nodes, in one or several pages
 * of the workspace. Each content is a Yjs document of its own (id = the synced id, blocks
 * in its `content` fragment, like a page), registered in the root document so that the
 * server authorizes it like the pages of the workspace:
 *
 *   synced: Y.Map<syncId, Y.Map>
 *     createdAt  number   creation date (ms)
 *     createdBy  string   account that created it (absent: unknown)
 *     editedAt   number   last change of its content (ms), `stamp.ts` (#36)
 *     editedBy   string   account of that change
 *     removedAt  number   removed by the server (#35): no page had shown it for the grace
 *                         period; its document is erased
 *
 * A content is not an item of the tree: it has no title, no place, no trash. Removing a
 * synced block from a page leaves its content for the other places (and for undo).
 */
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";

export const SYNCED = "synced";
const REMOVED_AT = "removedAt";

export function syncedOf(root: Y.Doc): Y.Map<Y.Map<unknown>> {
  return root.getMap(SYNCED);
}

/** A new synced content; its document is created when it opens. */
export function createSynced(root: Y.Doc, createdBy: string | null = null): string {
  const id = uuidv4();
  root.transact(() => {
    const entry = new Y.Map<unknown>();
    entry.set("createdAt", Date.now());
    if (createdBy) entry.set("createdBy", createdBy);
    syncedOf(root).set(id, entry);
  });
  return id;
}

/** True if the synced content belongs to this workspace (and was not removed). */
export function isSynced(root: Y.Doc, syncId: string): boolean {
  const entry = syncedOf(root).get(syncId);
  return entry instanceof Y.Map && !entry.has(REMOVED_AT);
}

/** True if the synced content belonged to this workspace and was removed (#35). */
export function isRemovedSynced(root: Y.Doc, syncId: string): boolean {
  const entry = syncedOf(root).get(syncId);
  return entry instanceof Y.Map && entry.has(REMOVED_AT);
}
