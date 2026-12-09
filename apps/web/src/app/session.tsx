/**
 * The user's session. The account is kept on the device: offline, the application still
 * opens with the local copies, and sync resumes when the network comes back.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { clearLocalDocuments } from "@trameo/sync/indexeddb";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo } from "react";
import { api } from "./api.ts";
import { serverMessage } from "./errors.ts";
import { startFiles, stopFiles } from "./files.ts";
import { useApplyFormats } from "./formats.ts";
import { forgetGenerationCheck, startWithGeneration } from "./generation.tsx";
import { t } from "./i18n.ts";
import { startSync, stopSync } from "./sync.ts";

export type User = Schemas["UserOut"];

const USER_KEY = "trameo.user";

function cachedUser(): User | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as User) : null;
  } catch {
    return null;
  }
}

function remember(user: User | null): void {
  try {
    if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
    else localStorage.removeItem(USER_KEY);
  } catch {
    // storage unavailable (private browsing): do without
  }
}

/** Erases everything Trameo keeps on the device: documents, account, workspace preferences. */
export async function forgetDevice(): Promise<void> {
  stopSync();
  forgetGenerationCheck();
  stopFiles();
  try {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith("trameo.") && key !== "trameo.theme") localStorage.removeItem(key);
    }
  } catch {
    // idem
  }
  await clearLocalDocuments();
}

export type SessionState =
  | { kind: "loading" }
  | { kind: "setup" }
  | { kind: "anonymous" }
  | { kind: "user"; user: User; offline: boolean };

interface SessionContextValue {
  state: SessionState;
  /** After sign-in or sign-up: reads the session again. */
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["session"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/auth/session");
      if (error || !data) throw new Error("session unavailable");
      return data;
    },
    retry: 1,
    staleTime: 5 * 60_000,
  });

  const fresh = query.data;
  const state = useMemo<SessionState>(() => {
    if (fresh) {
      if (fresh.user) return { kind: "user", user: fresh.user, offline: false };
      return fresh.setup_required ? { kind: "setup" } : { kind: "anonymous" };
    }
    if (query.isError) {
      // Server unreachable: go on with the last account known on this device.
      const user = cachedUser();
      return user ? { kind: "user", user, offline: true } : { kind: "anonymous" };
    }
    return { kind: "loading" };
  }, [fresh, query.isError]);

  const freshUser = fresh?.user ?? null;
  const loggedOut = fresh !== undefined && fresh.user === null;
  useEffect(() => {
    if (freshUser) {
      const previous = cachedUser();
      if (previous && previous.id !== freshUser.id) {
        // Another account than the device's: their local copies are not mixed.
        void forgetDevice().then(() => remember(freshUser));
      } else {
        remember(freshUser);
      }
    } else if (loggedOut) {
      // Session expired or closed elsewhere (another tab, #171). This tab lets go of the
      // account at once, even when another tab already erased what the device remembers:
      // its sync and file queue would otherwise keep the local databases open.
      stopSync();
      stopFiles();
      forgetGenerationCheck();
      if (cachedUser()) void forgetDevice();
    }
  }, [freshUser, loggedOut]);

  useApplyFormats(state.kind === "user" ? (state.user.preferences ?? null) : null);

  const userId = state.kind === "user" ? state.user.id : null;
  if (userId) {
    // Created at once (local copies and files are shown); they connect and send only once
    // the restore generation is checked (ADR 0019).
    startSync(userId);
    startFiles(userId);
  }
  useEffect(() => {
    if (userId) void startWithGeneration(userId);
  }, [userId]);

  const refresh = useCallback(async () => {
    await queryClient.invalidateQueries();
  }, [queryClient]);

  const logout = useCallback(async () => {
    try {
      await api.POST("/api/v1/auth/logout").catch(() => undefined);
      await forgetDevice();
    } finally {
      location.assign("/");
    }
  }, []);

  const value = useMemo(() => ({ state, refresh, logout }), [state, refresh, logout]);
  return <SessionContext value={value}>{children}</SessionContext>;
}

export function useSession(): SessionContextValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession outside SessionProvider");
  return value;
}

/** The signed-in account (always defined inside the application). */
export function useUser(): User {
  const { state } = useSession();
  if (state.kind !== "user") throw new Error("no account signed in");
  return state.user;
}

/**
 * Message of an API error: translated from its `code` (ADR 0027), else its `detail`, with
 * a capital first letter.
 */
export function errorMessage(error: unknown, fallback = t("An error occurred.")): string {
  const body =
    typeof error === "object" && error !== null ? (error as Record<string, unknown>) : {};
  const detail = body.detail;
  const text =
    serverMessage(body.code, body.params, typeof detail === "string" ? detail : null) ??
    (Array.isArray(detail) ? t("Check the fields of the form.") : fallback);
  return text.charAt(0).toUpperCase() + text.slice(1).replace(/([^.!?])$/, "$1.");
}
