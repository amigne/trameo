import { IndexeddbPersistence } from "y-indexeddb";
import * as Y from "yjs";
import type { LocalPersistence } from "./client.ts";

const PREFIX = "trameo:";

/**
 * Local persistence in IndexedDB: the document stays available offline. Each account has
 * its own databases (`trameo:<account>:<document>`), so that another account of the same
 * browser does not find its documents.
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
 * Longest wait for one deletion. A deletion queued behind another one that a tab still
 * holds open gets neither `success` nor `blocked` until that tab lets go (#171): the
 * caller (sign-out) goes on, and the browser completes the deletion later.
 */
const DELETE_TIMEOUT_MS = 2000;

function deleteDatabases(names: string[], timeout = DELETE_TIMEOUT_MS): Promise<void> {
  return Promise.all(
    names.map(
      (name) =>
        new Promise<void>((resolve) => {
          const timer = setTimeout(resolve, timeout);
          const done = () => {
            clearTimeout(timer);
            resolve();
          };
          const request = indexedDB.deleteDatabase(name);
          request.onsuccess = request.onerror = request.onblocked = done;
        }),
    ),
  ).then(() => undefined);
}

/**
 * Erases Trameo's local copies: all of them (sign-out), or those of one account (after a
 * restore, ADR 0019), queue of files to upload included.
 */
export async function clearLocalDocuments(account?: string): Promise<void> {
  await deleteDatabases(await databaseNames(account ? `${PREFIX}${account}:` : PREFIX));
}

/** Erases the local copies of some documents of an account (a workspace it lost, #42). */
export async function deleteLocalDocuments(account: string, docIds: string[]): Promise<void> {
  if (typeof indexedDB === "undefined") return;
  await deleteDatabases(docIds.map((id) => `${PREFIX}${account}:${id}`));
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
