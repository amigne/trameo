import { type ConnectionStatus, type OpenDocument, SyncClient } from "@trameo/sync";
import { indexeddbPersistence } from "@trameo/sync/indexeddb";
import { useEffect, useState, useSyncExternalStore } from "react";

function syncUrl(): string {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${location.host}/sync`;
}

/** Une seule connexion pour toute l'application. */
export const syncClient = new SyncClient({ url: syncUrl(), persistence: indexeddbPersistence });
syncClient.connect();

// Le navigateur sait avant nous quand le réseau revient : on se reconnecte tout de suite.
window.addEventListener("online", () => syncClient.connect());

export function useConnectionStatus(): ConnectionStatus {
  return useSyncExternalStore(
    (onChange) => syncClient.onStatus(onChange),
    () => syncClient.status,
  );
}

export interface DocumentState {
  document: OpenDocument | null;
  loaded: boolean;
  synced: boolean;
}

/** Ouvre un document le temps que le composant est monté (aucun si `docId` est null). */
export function useDocument(docId: string | null): DocumentState {
  const [state, setState] = useState<DocumentState>({
    document: null,
    loaded: false,
    synced: false,
  });

  useEffect(() => {
    if (docId === null) {
      setState({ document: null, loaded: false, synced: false });
      return;
    }
    const document = syncClient.open(docId);
    let active = true;
    setState({ document, loaded: false, synced: document.synced });
    void document.whenLoaded.then(() => {
      if (active) setState((s) => ({ ...s, loaded: true }));
    });
    const off = document.onSynced((synced) => {
      if (active) setState((s) => ({ ...s, synced }));
    });
    return () => {
      active = false;
      off();
      document.release();
    };
  }, [docId]);

  return state;
}
