import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import {
  PropertySnapshot,
  pagesOf,
  propertiesOf,
  readProperties,
  readTags,
  readTree,
  TagSnapshot,
  TreeSnapshot,
  tagsOf,
} from "@trameo/workspace";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type * as Y from "yjs";
import { api } from "./api.ts";
import { useUser } from "./session.tsx";
import { setStampRoot, useConnectionStatus, useDocument } from "./sync.ts";
import { setTemplateAuthor } from "./template-author.ts";

export type WorkspaceInfo = Schemas["WorkspaceOut"];
export type Role = WorkspaceInfo["role"];

export const roleLabel: Record<Role, string> = {
  owner: "Propriétaire",
  editor: "Éditeur",
  commenter: "Commentateur",
  viewer: "Lecteur",
};

export function canWrite(role: Role | undefined): boolean {
  return role === "owner" || role === "editor";
}

function read<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function write(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // stockage indisponible (navigation privée) : on s'en passe
  }
}

export const workspacesKey = ["workspaces"] as const;

/**
 * Les espaces du compte. La réponse du serveur est gardée sur l'appareil : l'application
 * s'ouvre hors ligne dès la deuxième visite.
 */
function useWorkspaces(userId: string): { workspaces: WorkspaceInfo[] | null; failed: boolean } {
  const cacheKey = `trameo.workspaces.${userId}`;
  const query = useQuery({
    queryKey: workspacesKey,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces");
      if (error || !data) throw new Error("espaces indisponibles");
      return data;
    },
    retry: 3,
  });
  useEffect(() => {
    if (query.data) write(cacheKey, query.data);
  }, [query.data, cacheKey]);
  const cached = useMemo(() => read<WorkspaceInfo[]>(cacheKey), [cacheKey]);
  const workspaces = query.data ?? cached;
  return { workspaces, failed: query.isError && !workspaces };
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

const EMPTY_TAGS = new TagSnapshot([]);

/** Instantané des tags de l'espace, recalculé à chaque changement. */
function useTags(doc: Y.Doc | null): TagSnapshot {
  const store = useMemo(() => {
    let snapshot = doc ? readTags(doc) : EMPTY_TAGS;
    return {
      subscribe(onChange: () => void) {
        if (!doc) return () => {};
        const tags = tagsOf(doc);
        const refresh = () => {
          snapshot = readTags(doc);
          onChange();
        };
        tags.observeDeep(refresh);
        refresh();
        return () => tags.unobserveDeep(refresh);
      },
      get: () => snapshot,
    };
  }, [doc]);
  return useSyncExternalStore(store.subscribe, store.get);
}

const EMPTY_PROPERTIES = new PropertySnapshot([]);

/** Workspace property definitions (ADR 0014), recomputed on every change. */
export function useProperties(doc: Y.Doc | null): PropertySnapshot {
  const store = useMemo(() => {
    let snapshot = doc ? readProperties(doc) : EMPTY_PROPERTIES;
    return {
      subscribe(onChange: () => void) {
        if (!doc) return () => {};
        const map = propertiesOf(doc);
        const refresh = () => {
          snapshot = readProperties(doc);
          onChange();
        };
        map.observeDeep(refresh);
        refresh();
        return () => map.unobserveDeep(refresh);
      },
      get: () => snapshot,
    };
  }, [doc]);
  return useSyncExternalStore(store.subscribe, store.get);
}

export interface WorkspaceState {
  info: WorkspaceInfo | null;
  /** Tous les espaces du compte, l'espace personnel d'abord. */
  workspaces: WorkspaceInfo[];
  select: (workspaceId: string) => void;
  /** Rôle permettant de modifier les pages (propriétaire ou éditeur). */
  canWrite: boolean;
  /** Document Yjs racine (arborescence), null tant que l'espace est inconnu. */
  doc: Y.Doc | null;
  tree: TreeSnapshot;
  tags: TagSnapshot;
  properties: PropertySnapshot;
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
  const user = useUser();
  const { workspaces, failed } = useWorkspaces(user.id);
  const selectedKey = `trameo.workspace.${user.id}`;
  const [selected, setSelected] = useState<string | null>(() => read<string>(selectedKey));
  const list = useMemo(() => workspaces ?? [], [workspaces]);
  const info = list.find((w) => w.id === selected) ?? list[0] ?? null;

  const select = useCallback(
    (workspaceId: string) => {
      setSelected(workspaceId);
      write(selectedKey, workspaceId);
    },
    [selectedKey],
  );

  const root = useDocument(info?.root_doc_id ?? null);
  const doc = root.document?.doc ?? null;
  const tree = useTree(doc);
  // Edits made on this device are recorded on this workspace (ADR 0022).
  useEffect(() => {
    setStampRoot(doc);
    return () => setStampRoot(null);
  }, [doc]);
  // `{{author}}` in templates (#19).
  useEffect(() => setTemplateAuthor(user.name || user.email), [user]);
  const tags = useTags(doc);
  const properties = useProperties(doc);
  const connection = useConnectionStatus();
  const refresh = useRefreshWorkspaces();
  // Reconnexion (réseau revenu, ou droits changés par le serveur) : on relit les rôles.
  const wasOnline = useRef(true);
  useEffect(() => {
    const online = connection === "online";
    if (online && !wasOnline.current) void refresh();
    wasOnline.current = online;
  }, [connection, refresh]);
  const loaded = root.loaded;
  const value = useMemo<WorkspaceState>(
    () => ({
      info,
      workspaces: list,
      select,
      canWrite: canWrite(info?.role) && root.denied === null,
      doc,
      tree,
      tags,
      properties,
      loaded,
      synced: root.synced,
      settled: loaded && (root.synced || connection !== "online" || root.denied === "read"),
      failed,
    }),
    [
      info,
      list,
      select,
      doc,
      tree,
      tags,
      properties,
      loaded,
      root.synced,
      root.denied,
      connection,
      failed,
    ],
  );
  return <WorkspaceContext value={value}>{children}</WorkspaceContext>;
}

/** Relit la liste des espaces (après une création, un renommage, un départ…). */
export function useRefreshWorkspaces(): () => Promise<void> {
  const queryClient = useQueryClient();
  return useCallback(
    () => queryClient.invalidateQueries({ queryKey: workspacesKey }),
    [queryClient],
  );
}

export function useWorkspace(): WorkspaceState {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace hors de WorkspaceProvider");
  return value;
}

export { pageLabel } from "./labels.ts";

export const kindLabel: Record<string, string> = {
  page: "Page",
  folder: "Dossier",
  database: "Base de données",
};

export function itemKindLabel(kind: string): string {
  return kindLabel[kind] ?? "Élément non pris en charge";
}
