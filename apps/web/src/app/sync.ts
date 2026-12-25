import {
  type ConnectionStatus,
  type Denial,
  type LocalPersistence,
  type OpenDocument,
  SyncClient,
} from "@trameo/sync";
import { indexeddbPersistence } from "@trameo/sync/indexeddb";
import { isCommentsDocId, stampTransaction } from "@trameo/workspace";
import { useEffect, useState, useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { native, nativeServer, nativeSyncUrl, syncTicket } from "./native.ts";
import { setUnsent, unsentDocuments } from "./unsent.ts";

export function syncUrl(): string {
  const server = nativeServer();
  if (server) return nativeSyncUrl(server);
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${location.host}/sync`;
}

/**
 * A single connection for the whole application. The client is created as soon as the
 * account is known (local copies show), but only connects with the restore generation
 * checked (ADR 0019, `generation.tsx`).
 */
let client: SyncClient | null = null;
let account: string | null = null;
let verified = false;
let onGeneration: ((current: string) => void) | null = null;
/** Root document of the open workspace, where edits are recorded (ADR 0022). */
let stampRoot: Y.Doc | null = null;

/** Records local edits of the open workspace's documents on its root document. */
export function setStampRoot(root: Y.Doc | null): void {
  stampRoot = root;
}

/** Called once the generation is checked: local copies held back until then open. */
let release: (() => void) | null = null;

/**
 * Local copies that only open once `ready` resolves. Until then the document has none: no
 * database is created that another tab, checking the same account, would take for copies of
 * an unknown generation and erase while this tab uses them (#171).
 */
function heldBack(
  open: (docId: string, doc: Y.Doc) => LocalPersistence,
  ready: Promise<void>,
): (docId: string, doc: Y.Doc) => LocalPersistence {
  return (docId, doc) => {
    let inner: LocalPersistence | null = null;
    let destroyed = false;
    const whenSynced = ready.then(() => {
      if (destroyed) return;
      inner = open(docId, doc);
      return inner.whenSynced;
    });
    return {
      whenSynced,
      destroy: () => {
        destroyed = true;
        inner?.destroy();
      },
    };
  };
}

/**
 * The client of an account. `holdLocal`: the account has no checked generation on this
 * device yet, its local copies wait for the check instead of opening at once.
 */
export function startSync(accountId: string, holdLocal = false): SyncClient {
  if (client && account === accountId) {
    if (client.status === "unauthorized" && verified) client.connect();
    return client;
  }
  client?.destroy();
  account = accountId;
  verified = false;
  const local = indexeddbPersistence(accountId);
  release = null;
  const ready = holdLocal ? new Promise<void>((resolve) => (release = resolve)) : null;
  client = new SyncClient({
    url: syncUrl(),
    // The native clients open the WebSocket with a ticket (ADR 0041), a browser with its cookie.
    ...(native ? { ticket: syncTicket } : {}),
    persistence: ready ? heldBack(local, ready) : local,
    onGeneration: (current) => onGeneration?.(current),
    onUnsent: (docId, unsent) => setUnsent(accountId, docId, unsent),
    onLocalTransaction: (docId, doc, transaction) => {
      if (!stampRoot || isCommentsDocId(docId)) return;
      try {
        stampTransaction(stampRoot, accountId, docId, doc, transaction);
      } catch (error) {
        // Never in the way of an edit.
        console.warn("edit stamp", error);
      }
    },
  });
  return client;
}

/** Connects once the generation of the local copies is checked (ADR 0019). */
export function connectSync(generation: string | null, whenOutdated: (current: string) => void) {
  if (!client) return;
  verified = true;
  release?.();
  release = null;
  onGeneration = whenOutdated;
  if (generation) client.setGeneration(generation);
  client.connect();
  if (account) sendUnsent(client, unsentDocuments(account));
}

/** Opens the documents changed offline until they are sent, shown or not (#860). */
function sendUnsent(from: SyncClient, ids: readonly string[]): void {
  for (const id of ids) {
    const document = from.open(id);
    const offs: (() => void)[] = [];
    const done = () => {
      for (const off of offs) off();
      document.release();
    };
    offs.push(document.onSynced((synced) => synced && done()));
    offs.push(document.onDenied((denied) => denied && done()));
  }
}

export function stopSync(): void {
  client?.destroy();
  client = null;
  release = null;
  account = null;
  verified = false;
}

const noop = () => {};

// The browser knows before us when the network comes back: reconnect at once.
window.addEventListener("online", () => {
  if (client && verified && client.status !== "unauthorized" && client.status !== "outdated") {
    client.connect();
  }
});

/** Status of the connection; "offline" when sync is stopped (sign-out). */
export function useConnectionStatus(): ConnectionStatus {
  return useSyncExternalStore(
    (onChange) => client?.onStatus(onChange) ?? noop,
    () => client?.status ?? "offline",
  );
}

export interface DocumentState {
  document: OpenDocument | null;
  loaded: boolean;
  synced: boolean;
  /** Server refusal: page not accessible (`read`) or read-only (`write`). */
  denied: Denial | null;
}

const CLOSED: DocumentState = { document: null, loaded: false, synced: false, denied: null };

/** Opens a document while the component is mounted (none if `docId` is null). */
export function useDocument(docId: string | null): DocumentState {
  const [state, setState] = useState<DocumentState>(CLOSED);
  // When the id changes, the previous state survives one render: it is not shown.
  const visible = state.document?.id === docId ? state : CLOSED;

  useEffect(() => {
    if (docId === null || client === null) {
      setState(CLOSED);
      return;
    }
    const document = client.open(docId);
    let active = true;
    setState({ document, loaded: false, synced: document.synced, denied: document.denied });
    void document.whenLoaded.then(() => {
      if (active) setState((s) => ({ ...s, loaded: true }));
    });
    const offSynced = document.onSynced((synced) => {
      if (active) setState((s) => ({ ...s, synced }));
    });
    const offDenied = document.onDenied((denied) => {
      if (active) setState((s) => ({ ...s, denied }));
    });
    return () => {
      active = false;
      offSynced();
      offDenied();
      document.release();
    };
  }, [docId]);

  return visible;
}

/** Loaded documents among those asked for, and a counter bumped on each of their changes. */
interface DocumentsState {
  readonly docs: ReadonlyMap<string, OpenDocument["doc"]>;
  readonly version: number;
}

const NO_DOCUMENTS: DocumentsState = { docs: new Map(), version: 0 };

/**
 * Opens several documents while the component is mounted (the sources of a database's
 * reverse columns, ADR 0054). A document shows once its local copy is loaded; one the
 * server refuses to show is left out.
 */
export function useDocuments(ids: readonly string[]): DocumentsState {
  const key = [...new Set(ids)].sort().join(",");
  const [state, setState] = useState<DocumentsState>(NO_DOCUMENTS);
  useEffect(() => {
    if (key === "" || client === null) {
      setState(NO_DOCUMENTS);
      return;
    }
    const opened = key.split(",").map((id) => client?.open(id) as OpenDocument);
    const loaded = new Set<string>();
    let active = true;
    let version = 0;
    const publish = () => {
      if (!active) return;
      version += 1;
      const docs = new Map<string, OpenDocument["doc"]>();
      for (const document of opened) {
        if (loaded.has(document.id) && document.denied !== "read")
          docs.set(document.id, document.doc);
      }
      setState({ docs, version });
    };
    const offs: (() => void)[] = [];
    for (const document of opened) {
      void document.whenLoaded.then(() => {
        loaded.add(document.id);
        publish();
      });
      document.doc.on("update", publish);
      offs.push(() => document.doc.off("update", publish));
      offs.push(document.onDenied(publish));
    }
    return () => {
      active = false;
      for (const off of offs) off();
      for (const document of opened) document.release();
    };
  }, [key]);
  return key === "" ? NO_DOCUMENTS : state;
}

/**
 * Opens a document long enough to read it (headings of another page, for example). Waits
 * for the local copy, and for the server's answer for at most `wait` ms when online.
 */
export async function readDocument<T>(
  docId: string,
  read: (doc: OpenDocument["doc"]) => T,
  wait = 1500,
): Promise<T> {
  const document = await holdDocument(docId, wait);
  try {
    return read(document.doc);
  } finally {
    document.release();
  }
}

/**
 * Opens a document to write into it outside a component (a move into a database, for
 * example): same wait as `readDocument`. The caller frees it with `release()`.
 */
export async function holdDocument(docId: string, wait = 1500): Promise<OpenDocument> {
  if (client === null) throw new Error("sync stopped");
  const document = client.open(docId);
  try {
    await document.whenLoaded;
    if (!document.synced && client.status === "online") {
      await new Promise<void>((resolve) => {
        const timer = window.setTimeout(done, wait);
        const off = document.onSynced((synced) => synced && done());
        function done() {
          window.clearTimeout(timer);
          off();
          resolve();
        }
      });
    }
    return document;
  } catch (error) {
    document.release();
    throw error;
  }
}
