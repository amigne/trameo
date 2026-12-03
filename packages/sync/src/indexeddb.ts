import { IndexeddbPersistence } from "y-indexeddb";
import * as Y from "yjs";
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

async function databaseNames(prefix: string): Promise<string[]> {
  if (typeof indexedDB === "undefined" || !("databases" in indexedDB)) return [];
  const databases = await indexedDB.databases();
  return databases
    .map((db) => db.name)
    .filter((name): name is string => !!name?.startsWith(prefix));
}

/**
 * Efface les copies locales de Trameo : toutes (déconnexion), ou celles d'un compte (après
 * une restauration, ADR 0019), file des fichiers à envoyer comprise.
 */
export async function clearLocalDocuments(account?: string): Promise<void> {
  const names = await databaseNames(account ? `${PREFIX}${account}:` : PREFIX);
  await Promise.all(
    names.map(
      (name) =>
        new Promise<void>((resolve) => {
          const request = indexedDB.deleteDatabase(name);
          request.onsuccess = request.onerror = request.onblocked = () => resolve();
        }),
    ),
  );
}

/** Other local bases of an account, which are not Yjs documents. */
const NOT_DOCUMENTS = new Set(["fichiers"]);

/** Ids of the documents an account keeps locally. */
export async function localDocumentIds(account: string): Promise<string[]> {
  const prefix = `${PREFIX}${account}:`;
  return (await databaseNames(prefix))
    .map((name) => name.slice(prefix.length))
    .filter((id) => !NOT_DOCUMENTS.has(id));
}

/** A local copy loaded into a new document (nothing is written back). */
export async function loadLocalDocument(account: string, docId: string): Promise<Y.Doc> {
  const doc = new Y.Doc();
  const persistence = new IndexeddbPersistence(`${PREFIX}${account}:${docId}`, doc);
  try {
    await persistence.whenSynced;
  } finally {
    await persistence.destroy();
  }
  return doc;
}
