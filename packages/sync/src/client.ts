/**
 * Client de synchro : une seule connexion WebSocket pour tous les documents ouverts.
 *
 * - Chaque document est un `Y.Doc`, modifiable même hors ligne.
 * - À chaque (re)connexion, on renvoie l'étape 1 de y-protocols pour chaque document :
 *   le serveur répond avec ce qui nous manque, puis demande ce qui lui manque.
 * - La persistance locale (IndexedDB dans le navigateur) est fournie par l'appelant.
 * - Sans session valide, le serveur ferme avec le code 4401 : on cesse de se reconnecter
 *   (statut « unauthorized ») jusqu'à un nouvel appel à `connect`.
 * - Un document refusé ne ferme pas la connexion : il reçoit un message d'accès refusé,
 *   en lecture (inaccessible) ou en écriture (lecture seule).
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

export type ConnectionStatus = "connecting" | "online" | "offline" | "unauthorized" | "outdated";

/** Refus du serveur : document inaccessible, ou accessible en lecture seulement. */
export type Denial = "read" | "write";

/** Codes de fermeture de `/sync` (voir `server/src/trameo/api/sync.py`). */
export const CLOSE_UNAUTHORIZED = 4401;
/** Another restore generation (ADR 0019): the close reason holds the current one. */
export const CLOSE_GENERATION = 4410;

export interface LocalPersistence {
  /** Résolue quand le contenu local est chargé dans le document. */
  readonly whenSynced: Promise<unknown>;
  destroy(): unknown;
}

export interface SyncClientOptions {
  /** URL WebSocket, par ex. `wss://notes.exemple.fr/sync`. */
  url: string;
  /** Persistance locale de chaque document (IndexedDB dans le navigateur). */
  persistence?: (docId: string, doc: Y.Doc) => LocalPersistence;
  /** Implémentation WebSocket (par défaut, celle de l'environnement). */
  WebSocket?: typeof WebSocket;
  /** Délais de reconnexion, en millisecondes. */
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
}

export interface OpenDocument {
  readonly id: string;
  readonly doc: Y.Doc;
  readonly awareness: awarenessProtocol.Awareness;
  /** Contenu local chargé (IndexedDB) : le document peut être affiché. */
  readonly whenLoaded: Promise<void>;
  /** Vrai quand le serveur a confirmé l'état depuis la dernière connexion. */
  readonly synced: boolean;
  onSynced(listener: (synced: boolean) => void): () => void;
  /** Dernier refus reçu depuis la connexion, ou null. */
  readonly denied: Denial | null;
  onDenied(listener: (denied: Denial | null) => void): () => void;
  /** Libère le document quand plus personne ne l'utilise. */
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
  refs: number;
  cleanup: () => void;
}

export class SyncClient {
  readonly #options: Required<
    Omit<SyncClientOptions, "persistence" | "generation" | "onGeneration" | "onLocalTransaction">
  > &
    Pick<SyncClientOptions, "persistence" | "onGeneration" | "onLocalTransaction">;
  #generation: string | null;
  readonly #entries = new Map<string, Entry>();
  readonly #statusListeners = new Set<(status: ConnectionStatus) => void>();
  #ws: WebSocket | null = null;
  #status: ConnectionStatus = "offline";
  #attempt = 0;
  #reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  #destroyed = false;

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

  /** Ouvre la connexion et la maintient (reconnexion automatique). */
  connect(): void {
    if (this.#destroyed || this.#ws) return;
    if (this.#reconnectTimer) clearTimeout(this.#reconnectTimer);
    this.#reconnectTimer = null;
    this.#setStatus("connecting");
    const ws = new this.#options.WebSocket(withGeneration(this.#options.url, this.#generation));
    ws.binaryType = "arraybuffer";
    this.#ws = ws;
    ws.onopen = () => {
      this.#attempt = 0;
      this.#setStatus("online");
      for (const entry of this.#entries.values()) this.#subscribe(entry);
    };
    ws.onmessage = (event: MessageEvent) => {
      if (event.data instanceof ArrayBuffer) this.#onMessage(new Uint8Array(event.data));
    };
    ws.onclose = (event: CloseEvent) => this.#onClose(ws, event.code, event.reason);
    ws.onerror = () => ws.close();
  }

  /** Coupe la connexion sans détruire les documents (ils restent modifiables hors ligne). */
  disconnect(): void {
    if (this.#reconnectTimer) clearTimeout(this.#reconnectTimer);
    this.#reconnectTimer = null;
    const ws = this.#ws;
    this.#ws = null;
    if (ws) {
      ws.onclose = null;
      ws.close();
    }
    this.#markAllUnsynced();
    this.#setStatus("offline");
  }

  destroy(): void {
    this.#destroyed = true;
    this.disconnect();
    for (const entry of this.#entries.values()) entry.cleanup();
    this.#entries.clear();
  }

  open(docId: string): OpenDocument {
    if (!DOC_ID_PATTERN.test(docId)) throw new Error(`identifiant de document invalide : ${docId}`);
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
      if (origin === this) return; // venue du serveur : ne pas la renvoyer
      const encoder = startFrame(id, MESSAGE_SYNC);
      syncProtocol.writeUpdate(encoder, update);
      this.#send(encoder);
    };
    const onAwareness = (
      { added, updated, removed }: { added: number[]; updated: number[]; removed: number[] },
      origin: unknown,
    ) => {
      if (origin === this) return;
      const changed = [...added, ...updated, ...removed];
      const encoder = startFrame(id, MESSAGE_AWARENESS);
      encoding.writeVarUint8Array(
        encoder,
        awarenessProtocol.encodeAwarenessUpdate(awareness, changed),
      );
      this.#send(encoder);
    };
    const onTransaction = (transaction: Y.Transaction) => {
      if (transaction.local) this.#options.onLocalTransaction?.(id, doc, transaction);
    };
    doc.on("update", onUpdate);
    doc.on("afterTransaction", onTransaction);
    awareness.on("update", onAwareness);

    return {
      id,
      doc,
      awareness,
      persistence,
      whenLoaded,
      synced: false,
      syncedListeners: new Set(),
      denied: null,
      deniedListeners: new Set(),
      refs: 0,
      cleanup: () => {
        doc.off("update", onUpdate);
        doc.off("afterTransaction", onTransaction);
        awareness.off("update", onAwareness);
        awarenessProtocol.removeAwarenessStates(awareness, [doc.clientID], "release");
        awareness.destroy();
        persistence?.destroy();
        doc.destroy();
      },
    };
  }

  #subscribe(entry: Entry): void {
    // Les droits ont pu changer depuis la dernière connexion : le serveur redira s'il refuse.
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
      if (kind === syncProtocol.messageYjsSyncStep2) this.#setSynced(entry, true);
    } else if (messageType === MESSAGE_AUTH) {
      // 0 = permission refusée, suivie de la raison (`read` ou `write`).
      if (decoding.readVarUint(decoder) === 0) {
        const reason = decoding.readVarString(decoder);
        this.#setDenied(entry, reason === "write" ? "write" : "read");
      }
    } else if (messageType === MESSAGE_AWARENESS) {
      awarenessProtocol.applyAwarenessUpdate(
        entry.awareness,
        decoding.readVarUint8Array(decoder),
        this,
      );
    }
  }

  #send(encoder: encoding.Encoder): void {
    const ws = this.#ws;
    if (ws?.readyState === 1) ws.send(encoding.toUint8Array(encoder));
  }

  #onClose(ws: WebSocket, code: number, reason = ""): void {
    if (this.#ws !== ws) return;
    this.#ws = null;
    this.#markAllUnsynced();
    if (code === CLOSE_GENERATION) {
      // Local copies of another timeline: never push them; the application starts over.
      this.#setStatus("outdated");
      this.#options.onGeneration?.(reason);
      return;
    }
    if (code === CLOSE_UNAUTHORIZED) {
      // Session absente ou expirée : inutile de réessayer sans nouvelle connexion.
      this.#setStatus("unauthorized");
      return;
    }
    this.#setStatus("offline");
    if (this.#destroyed) return;
    const { minReconnectDelay, maxReconnectDelay } = this.#options;
    const delay = Math.min(maxReconnectDelay, minReconnectDelay * 2 ** this.#attempt);
    this.#attempt += 1;
    this.#reconnectTimer = setTimeout(() => this.connect(), delay * (0.75 + Math.random() / 2));
  }

  #markAllUnsynced(): void {
    for (const entry of this.#entries.values()) {
      this.#setSynced(entry, false);
      // Les curseurs des autres ne sont plus fiables sans connexion.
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
