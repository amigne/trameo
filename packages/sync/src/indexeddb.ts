import { IndexeddbPersistence } from "y-indexeddb";
import type * as Y from "yjs";
import type { LocalPersistence } from "./client.ts";

const PREFIX = "trameo:";

/**
 * Persistance locale dans IndexedDB : le document reste disponible hors ligne.
 * Chaque compte a ses propres bases (`trameo:<compte>:<document>`), pour qu'un autre
 * compte du même navigateur ne retrouve pas ses documents.
 */
export function indexeddbPersistence(
  account: string,
): (docId: string, doc: Y.Doc) => LocalPersistence {
  return (docId, doc) => new IndexeddbPersistence(`${PREFIX}${account}:${docId}`, doc);
}

/** Efface toutes les copies locales de Trameo (déconnexion). */
export async function clearLocalDocuments(): Promise<void> {
  if (typeof indexedDB === "undefined" || !("databases" in indexedDB)) return;
  const databases = await indexedDB.databases();
  await Promise.all(
    databases
      .map((db) => db.name)
      .filter((name): name is string => !!name?.startsWith(PREFIX))
      .map(
        (name) =>
          new Promise<void>((resolve) => {
            const request = indexedDB.deleteDatabase(name);
            request.onsuccess = request.onerror = request.onblocked = () => resolve();
          }),
      ),
  );
}
