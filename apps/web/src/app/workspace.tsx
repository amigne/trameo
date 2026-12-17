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
import { t } from "./i18n.ts";
import { forgetLocalWorkspace, lostWorkspaces } from "./local-workspaces.ts";
import { useUser } from "./session.tsx";
import { setStampRoot, useConnectionStatus, useDocument } from "./sync.ts";
import { setTemplateAuthor } from "./template-author.ts";

export type WorkspaceInfo = Schemas["WorkspaceOut"];
export type Role = WorkspaceInfo["role"];

export const roleLabel: Record<Role, string> = {
  get owner() {
    return t("Owner");
  },
  get editor() {
    return t("Editor");
  },
  get commenter() {
    return t("Commenter");
  },
  get viewer() {
    return t("Reader");
  },
};

/** Roles offered when adding or inviting a member. */
export const OFFERED_ROLES: Role[] = ["owner", "editor", "commenter", "viewer"];

export function canWrite(role: Role | undefined): boolean {
  return role === "owner" || role === "editor";
}

/** Role allowing to comment on pages (ADR 0031). */
export function canComment(role: Role | undefined): boolean {
  return canWrite(role) || role === "commenter";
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
    // storage unavailable (private browsing): do without
  }
}

export const workspacesKey = ["workspaces"] as const;

/**
 * The account's workspaces. The server's answer is kept on the device: the application
 * opens offline from the second visit on.
 */
function useWorkspaces(userId: string): { workspaces: WorkspaceInfo[] | null; failed: boolean } {
  const cacheKey = `trameo.workspaces.${userId}`;
  const query = useQuery({
    // One entry per account: when a tab follows a sign-in made in another tab, the previous
    // account's list must not be taken for this one's, whose workspaces would look lost and
    // be erased from the device (#171).
    queryKey: [...workspacesKey, userId],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces");
      if (error || !data) throw new Error("workspaces unavailable");
      return data;
    },
    retry: 3,
  });
  useEffect(() => {
    if (!query.data) return;
    const before = read<WorkspaceInfo[]>(cacheKey);
    write(cacheKey, query.data);
    // Workspaces deleted, or left: their local copies go too (#42).
    for (const root of lostWorkspaces(before, query.data)) void forgetLocalWorkspace(userId, root);
  }, [query.data, cacheKey, userId]);
  const cached = useMemo(() => read<WorkspaceInfo[]>(cacheKey), [cacheKey]);
  const workspaces = query.data ?? cached;
  return { workspaces, failed: query.isError && !workspaces };
}

const EMPTY_TREE = new TreeSnapshot([]);

/** Snapshot of the tree, computed again on every change of the root document. */
export function useTree(doc: Y.Doc | null): TreeSnapshot {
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
        // The document may have changed between the creation of the store and the subscription.
        refresh();
        return () => pages.unobserveDeep(refresh);
      },
      get: () => snapshot,
    };
  }, [doc]);
  return useSyncExternalStore(store.subscribe, store.get);
}

const EMPTY_TAGS = new TagSnapshot([]);

/** Snapshot of the workspace's tags, computed again on every change. */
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
  /** All the account's workspaces, the personal workspace first. */
  workspaces: WorkspaceInfo[];
  select: (workspaceId: string) => void;
  /** Role allowing to change pages (owner or editor). */
  canWrite: boolean;
  /** Role allowing to comment on pages (owner, editor or commenter). */
  canComment: boolean;
  /** Role allowing to manage the workspace (owner): deletes any comment. */
  canManage: boolean;
  /** Root Yjs document (tree), null while the workspace is unknown. */
  doc: Y.Doc | null;
  tree: TreeSnapshot;
  tags: TagSnapshot;
  properties: PropertySnapshot;
  /** Local tree loaded (IndexedDB): it can be shown. */
  loaded: boolean;
  /** Tree confirmed by the server since the last connection. */
  synced: boolean;
  /** The tree will no longer change without an action: loaded and synced, or offline. */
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
  // Reconnection (network back, or rights changed by the server): read the roles again.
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
      canComment: canComment(info?.role) && root.denied !== "read",
      canManage: info?.role === "owner" && root.denied === null,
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

/** Reads the list of workspaces again (after a creation, a rename, a departure…). */
export function useRefreshWorkspaces(): () => Promise<void> {
  const queryClient = useQueryClient();
  return useCallback(
    () => queryClient.invalidateQueries({ queryKey: workspacesKey }),
    [queryClient],
  );
}

export function useWorkspace(): WorkspaceState {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace outside WorkspaceProvider");
  return value;
}

export { pageLabel } from "./labels.ts";

export const kindLabel: Record<string, string> = {
  get page() {
    return t("Page");
  },
  get folder() {
    return t("Folder");
  },
  get database() {
    return t("Database");
  },
};

export function itemKindLabel(kind: string): string {
  return kindLabel[kind] ?? t("Unsupported item");
}
