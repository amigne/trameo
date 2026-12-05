/**
 * Synced blocks (ADR 0028): contents shown by `syncedBlock` nodes, in one or several pages
 * of the workspace. Each content is a Yjs document of its own (id = the synced id, blocks
 * in its `content` fragment, like a page), registered in the root document so that the
 * server authorizes it like the pages of the workspace:
 *
 *   synced: Y.Map<syncId, Y.Map>
 *     createdAt  number   creation date (ms)
 *     createdBy  string   account that created it (absent: unknown)
 *
 * A content is not an item of the tree: it has no title, no place, no trash. Removing a
 * synced block from a page leaves its content for the other places (and for undo).
 */
import { uuidv4 } from "lib0/random";
import * as Y from "yjs";

export const SYNCED = "synced";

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

/** True if the synced content belongs to this workspace. */
export function isSynced(root: Y.Doc, syncId: string): boolean {
  return syncedOf(root).get(syncId) instanceof Y.Map;
}
