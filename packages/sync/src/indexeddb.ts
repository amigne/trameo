import { IndexeddbPersistence } from "y-indexeddb";
import type * as Y from "yjs";
import type { LocalPersistence } from "./client.ts";

/** Persistance locale dans IndexedDB : le document reste disponible hors ligne. */
export function indexeddbPersistence(docId: string, doc: Y.Doc): LocalPersistence {
  return new IndexeddbPersistence(`trameo:${docId}`, doc);
}
