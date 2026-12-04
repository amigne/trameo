import { type ConnectionStatus, type Denial, type OpenDocument, SyncClient } from "@trameo/sync";
import { indexeddbPersistence } from "@trameo/sync/indexeddb";
import { stampTransaction } from "@trameo/workspace";
import { useEffect, useState, useSyncExternalStore } from "react";
import type * as Y from "yjs";

export function syncUrl(): string {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${location.host}/sync`;
}

/**
 * Une seule connexion pour toute l'application. Le client est créé dès que le compte est
 * connu (les copies locales s'affichent), mais ne se connecte qu'avec la génération de
 * restauration vérifiée (ADR 0019, `generation.tsx`).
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

export function startSync(accountId: string): SyncClient {
  if (client && account === accountId) {
    if (client.status === "unauthorized" && verified) client.connect();
    return client;
  }
  client?.destroy();
  account = accountId;
  verified = false;
  client = new SyncClient({
    url: syncUrl(),
    persistence: indexeddbPersistence(accountId),
    onGeneration: (current) => onGeneration?.(current),
    onLocalTransaction: (docId, doc, transaction) => {
      if (!stampRoot) return;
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
  onGeneration = whenOutdated;
  if (generation) client.setGeneration(generation);
  client.connect();
}

export function stopSync(): void {
  client?.destroy();
  client = null;
  account = null;
  verified = false;
}

const noop = () => {};

// Le navigateur sait avant nous quand le réseau revient : on se reconnecte tout de suite.
window.addEventListener("online", () => {
  if (client && verified && client.status !== "unauthorized" && client.status !== "outdated") {
    client.connect();
  }
});

/** Statut de la connexion ; « offline » quand la synchro est arrêtée (déconnexion). */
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
  /** Refus du serveur : page inaccessible (`read`) ou en lecture seule (`write`). */
  denied: Denial | null;
}

const CLOSED: DocumentState = { document: null, loaded: false, synced: false, denied: null };

/** Ouvre un document le temps que le composant est monté (aucun si `docId` est null). */
export function useDocument(docId: string | null): DocumentState {
  const [state, setState] = useState<DocumentState>(CLOSED);
  // Au changement d'identifiant, l'état précédent survit un rendu : on ne le montre pas.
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

/**
 * Ouvre un document le temps de le lire (titres d'une autre page, par exemple). Attend la
 * copie locale, et la réponse du serveur pendant `wait` ms au plus si l'on est en ligne.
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
 * Ouvre un document pour y écrire hors d'un composant (déplacement vers une base, par
 * exemple) : même attente que `readDocument`. L'appelant le libère avec `release()`.
 */
export async function holdDocument(docId: string, wait = 1500): Promise<OpenDocument> {
  if (client === null) throw new Error("synchro arrêtée");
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
