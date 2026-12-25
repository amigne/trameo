/**
 * The user's session. The account is kept on the device: offline, the application still
 * opens with the local copies, and sync resumes when the network comes back.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { clearLocalDocuments } from "@trameo/sync/indexeddb";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
} from "react";
import { keysOfPreviousAccount } from "./account-keys.ts";
import { api } from "./api.ts";
import { serverMessage } from "./errors.ts";
import { startFiles, stopFiles } from "./files.ts";
import { useApplyFormats } from "./formats.ts";
import { forgetGenerationCheck, hasGeneration, startWithGeneration } from "./generation.tsx";
import { t } from "./i18n.ts";
import { disconnectNative, native, nativeServer } from "./native.ts";
import { keepSignOut, PENDING_LOGOUT, signOut } from "./pending-logout.ts";
import { forgetPush } from "./push.ts";
import { keepAnswersOf } from "./session-cache.ts";
import { startSync, stopSync } from "./sync.ts";
import { hasEnded, hasUnsent, keysOfEndedSession, markEnded } from "./unsent.ts";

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

/**
 * Erases what the device keeps for an account that is no longer the signed-in one, without
 * touching the account now signed in: its sync, files and preferences may already be in use,
 * here or in another tab (#171).
 */
async function forgetPreviousAccount(previous: string, current: string): Promise<void> {
  await stopPreviousPush();
  try {
    for (const key of keysOfPreviousAccount(Object.keys(localStorage), current, USER_KEY)) {
      localStorage.removeItem(key);
    }
  } catch {
    // storage unavailable (private browsing): do without
  }
  await clearLocalDocuments(previous);
}

/** Removes the account's Web Push channels sending to the endpoint with this hash. */
async function removePushChannels(hash: string): Promise<void> {
  const { data } = await api.GET("/api/v1/notifications/settings");
  for (const channel of data?.channels ?? []) {
    if (channel.kind !== "webpush" || channel.settings?.endpoint_hash !== hash) continue;
    await api.DELETE("/api/v1/notifications/channels/{channel_id}", {
      params: { path: { channel_id: channel.id } },
    });
  }
}

/**
 * Stops this browser's push subscription, which may still send another account's
 * notifications (#525): after a session that ended without "Sign out" (expired, closed
 * from another device), or when another account signs in. That account's channel can no
 * longer be removed from here: it fails at its next send, and the server drops it.
 */
async function stopPreviousPush(): Promise<void> {
  if (!native) await forgetPush(async () => undefined);
}

/**
 * After a session that ended without "Sign out": erases the device, unless it holds changes
 * the server has not received. Those stay, with the account they belong to, until it signs
 * in again (#860).
 */
async function endSession(account: string): Promise<void> {
  markEnded(true);
  if (!(await hasUnsent(account))) {
    // Signed in again meanwhile, here or in another tab: its copies are in use.
    if (hasEnded()) await forgetDevice();
    return;
  }
  if (!hasEnded()) return;
  await stopPreviousPush();
  try {
    for (const key of keysOfEndedSession(Object.keys(localStorage), account, USER_KEY)) {
      localStorage.removeItem(key);
    }
  } catch {
    // Storage unavailable (private browsing): do without.
  }
}

/** The name of the account whose changes wait on this device for its next sign-in. */
export async function waitingAccount(): Promise<string | null> {
  const user = cachedUser();
  return user && (await hasUnsent(user.id)) ? user.name : null;
}

/** Erases everything Trameo keeps on the device: documents, account, workspace preferences. */
export async function forgetDevice(): Promise<void> {
  stopSync();
  forgetGenerationCheck();
  stopFiles();
  await stopPreviousPush();
  try {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith("trameo.") && key !== "trameo.theme" && key !== PENDING_LOGOUT)
        localStorage.removeItem(key);
    }
  } catch {
    // idem
  }
  await clearLocalDocuments();
}

type SessionState =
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
      // A native client not connected to a server yet (ADR 0041): straight to its sign-in.
      if (native && !nativeServer()) return { user: null, setup_required: false };
      const { data, error, response } = await api.GET("/api/v1/auth/session");
      // The device's token was revoked (signed out from the browser, for example).
      const refused = native && response.status === 401;
      if (!refused && (error || !data)) throw new Error("session unavailable");
      const session = refused || !data ? { user: null, setup_required: false } : data;
      // Before anything is shown for the account that signs in. Without an earlier answer,
      // the account shown until now is the one the device remembers.
      const before = queryClient.getQueryData<{ user: User | null }>(["session"]);
      const previous = before ? before.user : cachedUser();
      keepAnswersOf(queryClient, previous?.id ?? null, session.user?.id ?? null);
      return session;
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
      // Server unreachable: go on with the last account known on this device, unless its
      // session has ended.
      const user = hasEnded() ? null : cachedUser();
      return user ? { kind: "user", user, offline: true } : { kind: "anonymous" };
    }
    return { kind: "loading" };
  }, [fresh, query.isError]);

  const freshUser = fresh?.user ?? null;
  const loggedOut = fresh !== undefined && fresh.user === null;
  // The account this tab last showed: a sign-out learnt late must not erase an account that
  // another tab has signed in since (#171).
  const shown = useRef<string | null>(null);
  useEffect(() => {
    if (freshUser) {
      shown.current = freshUser.id;
      const previous = cachedUser();
      remember(freshUser);
      markEnded(false);
      if (previous && previous.id !== freshUser.id) {
        // Another account than the device's: their local copies are not mixed. Only the
        // previous account's are erased: this account's sync has already started.
        void forgetPreviousAccount(previous.id, freshUser.id);
      }
    } else if (loggedOut) {
      // Session expired or closed elsewhere (another tab, #171). This tab lets go of the
      // account at once, even when another tab already erased what the device remembers:
      // its sync and file queue would otherwise keep the local databases open.
      stopSync();
      stopFiles();
      forgetGenerationCheck();
      // The device is erased (`endSession`) only while it remembers the account this tab showed, or when
      // this tab showed none (a session that expired while it was closed). When it remembers
      // another one, another tab has signed that one in since: its local copies are in use.
      const cached = cachedUser();
      if (cached && (shown.current === null || cached.id === shown.current))
        void endSession(cached.id);
      shown.current = null;
      // The application forgets the refused token, and asks for a server and a sign-in.
      if (native && nativeServer()) void disconnectNative();
    }
  }, [freshUser, loggedOut]);

  useApplyFormats(state.kind === "user" ? (state.user.preferences ?? null) : null);

  const userId = state.kind === "user" ? state.user.id : null;
  if (userId) {
    // Created at once (local copies and files are shown); they connect and send only once
    // the restore generation is checked (ADR 0019). An account whose generation the device
    // does not know yet opens its local copies only after that check (#171).
    startSync(userId, !hasGeneration(userId));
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
      if (native) await disconnectNative();
      else {
        // While the session is still open: its channel to this browser goes too (#466).
        await forgetPush(removePushChannels);
        await signOut();
      }
      await forgetDevice();
    } finally {
      keepSignOut();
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
