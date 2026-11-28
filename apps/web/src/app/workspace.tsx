import { useQuery } from "@tanstack/react-query";
import { pagesOf, readTree, TreeSnapshot } from "@trameo/workspace";
import {
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useMemo,
  useSyncExternalStore,
} from "react";
import type * as Y from "yjs";
import { api } from "./api.ts";
import { useConnectionStatus, useDocument } from "./sync.ts";

export interface WorkspaceInfo {
  id: string;
  name: string;
  root_doc_id: string;
}

const CACHE_KEY = "trameo.workspace";

function cachedWorkspace(): WorkspaceInfo | null {
  try {
    const raw = localStorage.getItem(CACHE_KEY);
    return raw ? (JSON.parse(raw) as WorkspaceInfo) : null;
  } catch {
    return null;
  }
}

/**
 * L'espace courant. La réponse du serveur est gardée sur l'appareil : l'application
 * s'ouvre hors ligne dès la deuxième visite.
 */
function useCurrentWorkspace(): { workspace: WorkspaceInfo | null; failed: boolean } {
  const query = useQuery({
    queryKey: ["workspaces"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces");
      if (error || !data) throw new Error("espaces indisponibles");
      return data;
    },
    retry: 3,
  });
  const fresh = query.data?.[0] ?? null;
  useEffect(() => {
    if (!fresh) return;
    try {
      localStorage.setItem(CACHE_KEY, JSON.stringify(fresh));
    } catch {
      // stockage indisponible (navigation privée) : on s'en passe
    }
  }, [fresh]);
  const workspace = fresh ?? cachedWorkspace();
  return { workspace, failed: query.isError && !workspace };
}

const EMPTY_TREE = new TreeSnapshot([]);

/** Instantané de l'arbre, recalculé à chaque changement du document racine. */
function useTree(doc: Y.Doc | null): TreeSnapshot {
  const store = useMemo(() => {
    let snapshot = doc ? readTree(doc) : EMPTY_TREE;
    return {
      subscribe(onChange: () => void) {
        if (!doc) return () => {};
        const pages = pagesOf(doc);
        const refresh = () => {
          snapshot = readTree(doc);
          onChange();
        };
        pages.observeDeep(refresh);
        // Le document a pu changer entre la création du magasin et l'abonnement.
        refresh();
        return () => pages.unobserveDeep(refresh);
      },
      get: () => snapshot,
    };
  }, [doc]);
  return useSyncExternalStore(store.subscribe, store.get);
}

export interface WorkspaceState {
  info: WorkspaceInfo | null;
  /** Document Yjs racine (arborescence), null tant que l'espace est inconnu. */
  doc: Y.Doc | null;
  tree: TreeSnapshot;
  /** Arbre local chargé (IndexedDB) : on peut l'afficher. */
  loaded: boolean;
  /** Arbre confirmé par le serveur depuis la dernière connexion. */
  synced: boolean;
  /** L'arbre ne changera plus sans action : chargé et synchronisé, ou hors ligne. */
  settled: boolean;
  failed: boolean;
}

const WorkspaceContext = createContext<WorkspaceState | null>(null);

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { workspace, failed } = useCurrentWorkspace();
  const root = useDocument(workspace?.root_doc_id ?? null);
  const doc = root.document?.doc ?? null;
  const tree = useTree(doc);
  const connection = useConnectionStatus();
  const loaded = root.loaded;
  const value = useMemo<WorkspaceState>(
    () => ({
      info: workspace,
      doc,
      tree,
      loaded,
      synced: root.synced,
      settled: loaded && (root.synced || connection === "offline"),
      failed,
    }),
    [workspace, doc, tree, loaded, root.synced, connection, failed],
  );
  return <WorkspaceContext value={value}>{children}</WorkspaceContext>;
}

export function useWorkspace(): WorkspaceState {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace hors de WorkspaceProvider");
  return value;
}

export function pageLabel(title: string): string {
  return title.trim() || "Sans titre";
}
