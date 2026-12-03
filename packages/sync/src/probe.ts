/**
 * Local copies against the server after a restore (ADR 0019). Each local document is
 * loaded from IndexedDB and its state vector sent; the server answers with its own state
 * vector, from which we compute what it lacks. Nothing is ever sent back: the restored
 * state must not be overwritten.
 */
import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";
import * as syncProtocol from "y-protocols/sync";
import * as Y from "yjs";
import { CLOSE_GENERATION, CLOSE_UNAUTHORIZED, withGeneration } from "./client.ts";
import { DOC_ID_PATTERN, MESSAGE_AUTH, MESSAGE_SYNC, readFrame, startFrame } from "./frames.ts";
import { loadLocalDocument, localDocumentIds } from "./indexeddb.ts";

export interface LocalDocument {
  readonly id: string;
  /** The local copy, as it was in IndexedDB. */
  readonly doc: Y.Doc;
  /** True when the server lacks part of it (or the server did not answer for it). */
  readonly missing: boolean;
}

export interface ProbeOptions {
  url: string;
  generation: string;
  account: string;
  WebSocket?: typeof WebSocket;
  /** Time allowed for the server to answer, in milliseconds. */
  timeout?: number;
}

/**
 * True when an update brings no new item. Its delete set is left out: Yjs always writes the
 * whole delete set, including deletions the server already knows, so it cannot tell. A
 * deletion made after the backup is not reported; no content is lost by it.
 */
export function hasNoNewItems(update: Uint8Array): boolean {
  return Y.decodeUpdate(update).structs.length === 0;
}

/** Local documents of an account, each marked when the server lacks part of it. */
export async function probeLocalDocuments(options: ProbeOptions): Promise<LocalDocument[]> {
  const ids = (await localDocumentIds(options.account)).filter((id) => DOC_ID_PATTERN.test(id));
  const docs = new Map<string, Y.Doc>();
  for (const id of ids) {
    const doc = await loadLocalDocument(options.account, id);
    // An empty copy (opened, never written) has nothing to lose.
    if (!hasNoNewItems(Y.encodeStateAsUpdate(doc))) docs.set(id, doc);
  }
  if (docs.size === 0) return [];
  const answers = await askStateVectors(options, docs);
  return [...docs].map(([id, doc]) => {
    const vector = answers.get(id);
    const missing =
      vector === undefined || vector === null || !hasNoNewItems(Y.encodeStateAsUpdate(doc, vector));
    return { id, doc, missing };
  });
}

/**
 * The server's state vector of each document (null when it refuses to show it). Resolves
 * with what it got when every document answered or the time is up.
 */
function askStateVectors(
  options: ProbeOptions,
  docs: ReadonlyMap<string, Y.Doc>,
): Promise<Map<string, Uint8Array | null>> {
  const Socket = options.WebSocket ?? globalThis.WebSocket;
  const answers = new Map<string, Uint8Array | null>();
  return new Promise((resolve, reject) => {
    const ws = new Socket(withGeneration(options.url, options.generation));
    ws.binaryType = "arraybuffer";
    const finish = () => {
      clearTimeout(timer);
      ws.onclose = null;
      ws.close();
      resolve(answers);
    };
    const timer = setTimeout(finish, options.timeout ?? 5_000);
    ws.onopen = () => {
      for (const [id, doc] of docs) {
        const encoder = startFrame(id, MESSAGE_SYNC);
        syncProtocol.writeSyncStep1(encoder, doc);
        ws.send(encoding.toUint8Array(encoder));
      }
    };
    ws.onmessage = (event: MessageEvent) => {
      if (!(event.data instanceof ArrayBuffer)) return;
      const { docId, messageType, decoder } = readFrame(new Uint8Array(event.data));
      if (!docs.has(docId)) return;
      if (messageType === MESSAGE_SYNC) {
        // Only the server's step 1 matters; its step 2 and updates are ignored, and never
        // answered (answering would push the local state).
        if (decoding.readVarUint(decoder) === syncProtocol.messageYjsSyncStep1) {
          answers.set(docId, decoding.readVarUint8Array(decoder));
        }
      } else if (messageType === MESSAGE_AUTH) {
        answers.set(docId, null);
      }
      if (answers.size === docs.size) finish();
    };
    ws.onerror = () => ws.close();
    ws.onclose = (event: CloseEvent) => {
      clearTimeout(timer);
      if (event.code === CLOSE_UNAUTHORIZED) reject(new Error("unauthorized"));
      else if (event.code === CLOSE_GENERATION) reject(new Error("generation changed"));
      else resolve(answers);
    };
  });
}
