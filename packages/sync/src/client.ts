/**
 * Sync client: a single WebSocket connection for all the open documents.
 *
 * - Each document is a `Y.Doc`, editable even offline.
 * - On each (re)connection, step 1 of y-protocols is sent again for each document: the
 *   server answers with what we lack, then asks for what it lacks.
 * - Local persistence (IndexedDB in the browser) is given by the caller.
 * - Without a valid session, the server closes with code 4401: reconnecting stops (status
 *   "unauthorized") until a new call to `connect`.
 * - A refused document does not close the connection: it gets an access-refused message,
 *   for reading (not accessible) or for writing (read-only).
 */
import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";
import * as awarenessProtocol from "y-protocols/awareness";
import * as syncProtocol from "y-protocols/sync";
import * as Y from "yjs";
import {
  DOC_ID_PATTERN,
  MESSAGE_AUTH,
  MESSAGE_AWARENESS,
  MESSAGE_SYNC,
  readFrame,
  startFrame,
} from "./frames.ts";

/** Shortest time between two sendings of the presence in a document, in milliseconds. */
const PRESENCE_EVERY = 100;

export type ConnectionStatus = "connecting" | "online" | "offline" | "unauthorized" | "outdated";

/** Server refusal: document not accessible, or accessible read-only. */
export type Denial = "read" | "write";

/** Close codes of `/sync` (see `server/src/trameo/api/sync.py`). */
export const CLOSE_UNAUTHORIZED = 4401;
/** Another restore generation (ADR 0019): the close reason holds the current one. */
export const CLOSE_GENERATION = 4410;

export interface LocalPersistence {
  /** Resolved when the local content is loaded into the document. */
  readonly whenSynced: Promise<unknown>;
  /**
   * Reads the local content again: loads what another tab of the device stored since, whose
   * changes this one does not have (#988).
   */
  refresh?(): Promise<unknown>;
  destroy(): unknown;
}

export interface SyncClientOptions {
  /** WebSocket URL, e.g. `wss://notes.example.org/sync`. */
  url: string;
  /** Local persistence of each document (IndexedDB in the browser). */
  persistence?: (docId: string, doc: Y.Doc) => LocalPersistence;
  /** WebSocket implementation (by default, the environment's). */
  WebSocket?: typeof WebSocket;
  /** Reconnection delays, in milliseconds. */
  minReconnectDelay?: number;
  maxReconnectDelay?: number;
  /**
   * Restore generation of the local copies (ADR 0019), sent when connecting. The server
   * refuses another one: `onGeneration` then gets the current one and the client stops.
   */
  generation?: string | null;
  onGeneration?: (current: string) => void;
  /**
   * Called after each local transaction of an open document (an edit on this device; updates
   * from the server or the local copy are not local), e.g. to record who changed what.
   */
  onLocalTransaction?: (docId: string, doc: Y.Doc, transaction: Y.Transaction) => void;
  /**
   * Called when a document holds changes of this device the server has not received
   * (`true`), then once it was sent everything (`false`) (#860). `mark`: for `false`, the
   * mark that is lifted (see `unsentMark`); undefined when the server refuses the changes.
   */
  onUnsent?: (docId: string, unsent: boolean, mark?: string) => void;
  /**
   * The mark a document carries while changes stored on this device wait, by any tab, or
   * null. It changes with each new change: only the one read before the local copy was sent
   * is lifted (#988).
   */
  unsentMark?: (docId: string) => string | null;
  /**
   * Native clients (ADR 0041): a single-use ticket fetched before each connection, added to
   * the URL. Resolves to null when the credentials are no longer valid (the client then
   * stops, `unauthorized`); a rejection is a network failure, retried like a closed socket.
   */
  ticket?: () => Promise<string | null>;
}

export interface OpenDocument {
  readonly id: string;
  readonly doc: Y.Doc;
  readonly awareness: awarenessProtocol.Awareness;
  /** Local content loaded (IndexedDB): the document can be shown. */
  readonly whenLoaded: Promise<void>;
  /** True when the server confirmed the state since the last connection. */
  readonly synced: boolean;
  onSynced(listener: (synced: boolean) => void): () => void;
  /** Last refusal received since the connection, or null. */
  readonly denied: Denial | null;
  onDenied(listener: (denied: Denial | null) => void): () => void;
  /** Called each time the server has been sent all this device holds, local copy included. */
  onSent(listener: () => void): () => void;
  /** Frees the document when nobody uses it any more. */
  release(): void;
}

interface Entry {
  id: string;
  doc: Y.Doc;
  awareness: awarenessProtocol.Awareness;
  persistence: LocalPersistence | undefined;
  whenLoaded: Promise<void>;
  synced: boolean;
  syncedListeners: Set<(synced: boolean) => void>;
  denied: Denial | null;
  deniedListeners: Set<(denied: Denial | null) => void>;
  /** The local copy is in the document. */
  loaded: boolean;
  /** The server was sent what it lacked, since the last connection. */
  answered: boolean;
  sentListeners: Set<() => void>;
  /** When this device last changed the document (0: never). */
  changedAt: number;
  refs: number;
  cleanup: () => void;
}

/**
 * A change made this long (ms) before a connection drops may not have arrived: the browser
 * can take that long to notice that the network is gone.
 */
const UNSURE = 120_000;

/** A connection that stays up this long (ms) resets the reconnection backoff (#553). */
export const STABLE_CONNECTION = 10_000;

export class SyncClient {
  readonly #options: Required<
    Omit<
      SyncClientOptions,
      | "persistence"
      | "generation"
      | "onGeneration"
      | "onLocalTransaction"
      | "onUnsent"
      | "unsentMark"
      | "ticket"
    >
  > &
    Pick<
      SyncClientOptions,
      "persistence" | "onGeneration" | "onLocalTransaction" | "onUnsent" | "unsentMark" | "ticket"
    >;
  #generation: string | null;
  readonly #entries = new Map<string, Entry>();
  readonly #statusListeners = new Set<(status: ConnectionStatus) => void>();
  #ws: WebSocket | null = null;
  #status: ConnectionStatus = "offline";
  #attempt = 0;
  #reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  #stableTimer: ReturnType<typeof setTimeout> | null = null;
  #destroyed = false;
  /** The ticket being fetched for the next connection (native clients). */
  #pending: object | null = null;

  constructor(options: SyncClientOptions) {
    this.#options = {
      WebSocket: globalThis.WebSocket,
      minReconnectDelay: 500,
      maxReconnectDelay: 10_000,
      ...options,
    };
    this.#generation = options.generation ?? null;
  }

  /** Generation sent at the next connection (ADR 0019). */
  setGeneration(generation: string): void {
    this.#generation = generation;
  }

  get status(): ConnectionStatus {
    return this.#status;
  }

  onStatus(listener: (status: ConnectionStatus) => void): () => void {
    this.#statusListeners.add(listener);
    return () => this.#statusListeners.delete(listener);
  }

  /** Opens the connection and keeps it up (automatic reconnection). */
  connect(): void {
    if (this.#destroyed || this.#ws || this.#pending) return;
    if (this.#reconnectTimer) clearTimeout(this.#reconnectTimer);
    this.#reconnectTimer = null;
    this.#setStatus("connecting");
    const ticket = this.#options.ticket;
    if (!ticket) {
      this.#open(withGeneration(this.#options.url, this.#generation));
      return;
    }
    const pending = {};
    this.#pending = pending;
    ticket().then(
      (value) => {
        if (this.#pending !== pending) return;
        this.#pending = null;
        if (value === null) {
          this.#setStatus("unauthorized");
          return;
        }
        this.#open(withTicket(withGeneration(this.#options.url, this.#generation), value));
      },
      () => {
        if (this.#pending !== pending) return;
        this.#pending = null;
        this.#setStatus("offline");
        this.#retry();
      },
    );
  }

  #open(url: string): void {
    let ws: WebSocket;
    try {
      ws = new this.#options.WebSocket(url);
    } catch {
      // An address the browser refuses, or no network stack: try again later (#553).
      this.#setStatus("offline");
      this.#retry();
      return;
    }
    ws.binaryType = "arraybuffer";
    this.#ws = ws;
    ws.onopen = () => {
      this.#setStatus("online");
      // Opened is not enough to reset the backoff (#553): a server that accepts and then
      // drops at once would be retried at the shortest delay forever. A completed sync,
      // or a connection that stays up, resets it.
      this.#clearStableTimer();
      this.#stableTimer = setTimeout(() => {
        this.#stableTimer = null;
        this.#attempt = 0;
      }, STABLE_CONNECTION);
      for (const entry of this.#entries.values()) this.#subscribe(entry);
    };
    ws.onmessage = (event: MessageEvent) => {
      if (!(event.data instanceof ArrayBuffer)) return;
      try {
        this.#onMessage(new Uint8Array(event.data));
      } catch {
        // A truncated or malformed frame (#553): the state of the exchange is unknown,
        // start over on a new connection.
        if (this.#ws === ws) ws.close();
      }
    };
    ws.onclose = (event: CloseEvent) => this.#onClose(ws, event.code, event.reason);
    ws.onerror = () => ws.close();
  }

  /** Cuts the connection without destroying the documents (they stay editable offline). */
  disconnect(): void {
    this.#pending = null;
    if (this.#reconnectTimer) clearTimeout(this.#reconnectTimer);
    this.#reconnectTimer = null;
    this.#clearStableTimer();
    const ws = this.#ws;
    this.#ws = null;
    if (ws) {
      ws.onclose = null;
      ws.close();
    }
    this.#markAllUnsynced(true);
    this.#setStatus("offline");
  }

  destroy(): void {
    this.#destroyed = true;
    this.disconnect();
    for (const entry of this.#entries.values()) entry.cleanup();
    this.#entries.clear();
  }

  open(docId: string): OpenDocument {
    if (this.#destroyed) throw new Error("sync client destroyed");
    if (!DOC_ID_PATTERN.test(docId)) throw new Error(`invalid document id: ${docId}`);
    let entry = this.#entries.get(docId);
    if (!entry) {
      entry = this.#createEntry(docId);
      this.#entries.set(docId, entry);
      if (this.#ws?.readyState === 1) this.#subscribe(entry);
    }
    entry.refs += 1;
    const current = entry;
    let released = false;
    return {
      id: docId,
      doc: current.doc,
      awareness: current.awareness,
      whenLoaded: current.whenLoaded,
      get synced() {
        return current.synced;
      },
      onSynced: (listener) => {
        current.syncedListeners.add(listener);
        return () => current.syncedListeners.delete(listener);
      },
      get denied() {
        return current.denied;
      },
      onDenied: (listener) => {
        current.deniedListeners.add(listener);
        return () => current.deniedListeners.delete(listener);
      },
      onSent: (listener) => {
        current.sentListeners.add(listener);
        return () => current.sentListeners.delete(listener);
      },
      release: () => {
        if (released) return;
        released = true;
        current.refs -= 1;
        if (current.refs === 0) {
          current.cleanup();
          this.#entries.delete(docId);
        }
      },
    };
  }

  #createEntry(id: string): Entry {
    const doc = new Y.Doc();
    const awareness = new awarenessProtocol.Awareness(doc);
    const persistence = this.#options.persistence?.(id, doc);
    const whenLoaded = persistence
      ? persistence.whenSynced.then(() => undefined)
      : Promise.resolve();

    const onUpdate = (update: Uint8Array, origin: unknown) => {
      if (origin === this) return; // came from the server: do not send it back
      const encoder = startFrame(id, MESSAGE_SYNC);
      syncProtocol.writeUpdate(encoder, update);
      this.#send(encoder);
    };
    // Presence follows every key: sent at most every `PRESENCE_EVERY`, the last state always.
    // Above its rate, the server drops it, and the cursor would stay behind (#1065).
    let presence: Set<number> | null = null;
    let presenceTimer: ReturnType<typeof setTimeout> | undefined;
    const sendPresence = (changed: number[]) => {
      const encoder = startFrame(id, MESSAGE_AWARENESS);
      encoding.writeVarUint8Array(
        encoder,
        awarenessProtocol.encodeAwarenessUpdate(awareness, changed),
      );
      this.#send(encoder);
    };
    const nextPresence = () => {
      const waiting = presence;
      presence = null;
      if (!waiting?.size) return;
      sendPresence([...waiting]);
      presence = new Set();
      presenceTimer = setTimeout(nextPresence, PRESENCE_EVERY);
    };
    const onAwareness = (
      { added, updated, removed }: { added: number[]; updated: number[]; removed: number[] },
      origin: unknown,
    ) => {
      if (origin === this) return;
      const changed = [...added, ...updated, ...removed];
      if (origin === "release") {
        clearTimeout(presenceTimer);
        sendPresence(changed);
        return;
      }
      if (presence) {
        for (const client of changed) presence.add(client);
        return;
      }
      presence = new Set(changed);
      nextPresence();
    };
    const onTransaction = (transaction: Y.Transaction) => {
      if (transaction.local) this.#options.onLocalTransaction?.(id, doc, transaction);
    };
    const onLocalUpdate = (
      _update: Uint8Array,
      _origin: unknown,
      _doc: Y.Doc,
      transaction: Y.Transaction,
    ) => {
      if (!transaction.local) return;
      entry.changedAt = Date.now();
      if (!entry.synced) this.#options.onUnsent?.(id, true);
    };
    doc.on("update", onUpdate);
    doc.on("update", onLocalUpdate);
    doc.on("afterTransaction", onTransaction);
    awareness.on("update", onAwareness);

    const entry: Entry = {
      id,
      doc,
      awareness,
      persistence,
      whenLoaded,
      synced: false,
      syncedListeners: new Set(),
      denied: null,
      deniedListeners: new Set(),
      loaded: persistence === undefined,
      answered: false,
      sentListeners: new Set(),
      changedAt: 0,
      refs: 0,
      cleanup: () => {
        doc.off("update", onUpdate);
        doc.off("update", onLocalUpdate);
        doc.off("afterTransaction", onTransaction);
        // Before unsubscribing from it: the others learn that this client left (#88).
        awarenessProtocol.removeAwarenessStates(awareness, [doc.clientID], "release");
        awareness.off("update", onAwareness);
        awareness.destroy();
        persistence?.destroy();
        doc.destroy();
      },
    };
    void whenLoaded.then(() => {
      entry.loaded = true;
      this.#whenSent(entry);
    });
    return entry;
  }

  /**
   * Everything is sent once the server has said what it lacks and the local copy is loaded,
   * in either order: what is loaded after the answer is sent as it comes. When the document
   * is marked as waiting, the local copy is read again first: the changes may be those of
   * another tab, closed since, which this one never loaded (#988).
   */
  #whenSent(entry: Entry): void {
    if (!entry.loaded || !entry.answered) return;
    const mark = this.#options.unsentMark?.(entry.id);
    const refresh = entry.persistence?.refresh?.bind(entry.persistence);
    if (typeof mark !== "string" || !refresh) {
      this.#sent(entry, mark ?? undefined);
      return;
    }
    const ws = this.#ws;
    // Within the promise: a database the browser closed makes the reading throw at once (#1052).
    new Promise<unknown>((resolve) => resolve(refresh())).then(
      () => {
        // Dropped or freed meanwhile: the next exchange does it again.
        if (this.#ws !== ws || !entry.answered || this.#entries.get(entry.id) !== entry) return;
        // Just sent: in doubt if the connection drops now.
        entry.changedAt = Date.now();
        this.#sent(entry, mark);
      },
      // Unreadable: nothing says that all was sent, the mark stays.
      (error) => console.warn("sync: local copy not read again", error),
    );
  }

  #sent(entry: Entry, mark: string | undefined): void {
    this.#options.onUnsent?.(entry.id, false, mark);
    for (const listener of [...entry.sentListeners]) listener();
  }

  #subscribe(entry: Entry): void {
    // Rights may have changed since the last connection: the server will say again if it refuses.
    this.#setDenied(entry, null);
    const encoder = startFrame(entry.id, MESSAGE_SYNC);
    syncProtocol.writeSyncStep1(encoder, entry.doc);
    this.#send(encoder);
    if (entry.awareness.getLocalState() !== null) {
      const aw = startFrame(entry.id, MESSAGE_AWARENESS);
      encoding.writeVarUint8Array(
        aw,
        awarenessProtocol.encodeAwarenessUpdate(entry.awareness, [entry.doc.clientID]),
      );
      this.#send(aw);
    }
  }

  #onMessage(data: Uint8Array): void {
    const { docId, messageType, decoder } = readFrame(data);
    const entry = this.#entries.get(docId);
    if (!entry) return;
    if (messageType === MESSAGE_SYNC) {
      const reply = startFrame(docId, MESSAGE_SYNC);
      const replyStart = encoding.length(reply);
      const kind = syncProtocol.readSyncMessage(decoder, reply, entry.doc, this);
      if (encoding.length(reply) > replyStart) this.#send(reply);
      // The server said what it has: it was just sent everything else.
      if (kind === syncProtocol.messageYjsSyncStep1) {
        entry.answered = true;
        this.#whenSent(entry);
      }
      if (kind === syncProtocol.messageYjsSyncStep2) {
        // A completed exchange: the server works, the next drop starts again from the
        // shortest delay (#553).
        this.#attempt = 0;
        this.#setSynced(entry, true);
      }
    } else if (messageType === MESSAGE_AUTH) {
      // 0 = permission denied, followed by the reason (`read` or `write`).
      if (decoding.readVarUint(decoder) === 0) {
        const reason = decoding.readVarString(decoder);
        this.#setDenied(entry, reason === "write" ? "write" : "read");
        // Changes the server refuses will never be sent.
        this.#options.onUnsent?.(docId, false);
      }
    } else if (messageType === MESSAGE_AWARENESS) {
      const presence = decoding.readVarUint8Array(decoder);
      try {
        awarenessProtocol.applyAwarenessUpdate(entry.awareness, presence, this);
      } catch (error) {
        // Someone's presence that cannot be read or shown never stops the changes.
        console.warn("sync: presence ignored", error);
      }
    }
  }

  #send(encoder: encoding.Encoder): void {
    const ws = this.#ws;
    if (ws?.readyState === 1) ws.send(encoding.toUint8Array(encoder));
  }

  #onClose(ws: WebSocket, code: number, reason = ""): void {
    if (this.#ws !== ws) return;
    this.#ws = null;
    this.#clearStableTimer();
    // The server closed it for lack of a session: until then, it was receiving.
    this.#markAllUnsynced(code !== CLOSE_UNAUTHORIZED);
    if (code === CLOSE_GENERATION) {
      // Local copies of another timeline: never push them; the application starts over.
      this.#setStatus("outdated");
      this.#options.onGeneration?.(reason);
      return;
    }
    if (code === CLOSE_UNAUTHORIZED) {
      // Session missing or expired: no point retrying without a new sign-in.
      this.#setStatus("unauthorized");
      return;
    }
    this.#setStatus("offline");
    this.#retry();
  }

  #clearStableTimer(): void {
    if (this.#stableTimer) clearTimeout(this.#stableTimer);
    this.#stableTimer = null;
  }

  #retry(): void {
    if (this.#destroyed) return;
    const { minReconnectDelay, maxReconnectDelay } = this.#options;
    const delay = Math.min(maxReconnectDelay, minReconnectDelay * 2 ** this.#attempt);
    this.#attempt += 1;
    this.#reconnectTimer = setTimeout(() => this.connect(), delay * (0.75 + Math.random() / 2));
  }

  /** `unsure`: the last changes may have been sent into a connection already dead. */
  #markAllUnsynced(unsure: boolean): void {
    for (const entry of this.#entries.values()) {
      if (unsure && entry.synced && Date.now() - entry.changedAt < UNSURE) {
        this.#options.onUnsent?.(entry.id, true);
      }
      entry.answered = false;
      this.#setSynced(entry, false);
      // The others' cursors are no longer reliable without a connection.
      const others = [...entry.awareness.getStates().keys()].filter(
        (client) => client !== entry.doc.clientID,
      );
      awarenessProtocol.removeAwarenessStates(entry.awareness, others, this);
    }
  }

  #setSynced(entry: Entry, synced: boolean): void {
    if (entry.synced === synced) return;
    entry.synced = synced;
    for (const listener of entry.syncedListeners) listener(synced);
  }

  #setDenied(entry: Entry, denied: Denial | null): void {
    if (entry.denied === denied) return;
    entry.denied = denied;
    for (const listener of entry.deniedListeners) listener(denied);
  }

  #setStatus(status: ConnectionStatus): void {
    if (this.#status === status) return;
    this.#status = status;
    for (const listener of this.#statusListeners) listener(status);
  }
}

/** `/sync` address with the restore generation (ADR 0019). */
export function withGeneration(url: string, generation: string | null | undefined): string {
  if (!generation) return url;
  return `${url}${url.includes("?") ? "&" : "?"}generation=${encodeURIComponent(generation)}`;
}

/** `/sync` address with the single-use ticket of a native client (ADR 0041). */
export function withTicket(url: string, ticket: string): string {
  return `${url}${url.includes("?") ? "&" : "?"}ticket=${encodeURIComponent(ticket)}`;
}
