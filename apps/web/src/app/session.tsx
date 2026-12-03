/**
 * Session de l'utilisateur. Le compte est gardé sur l'appareil : hors ligne, l'application
 * s'ouvre quand même avec les copies locales, et la synchro reprend au retour du réseau.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { clearLocalDocuments } from "@trameo/sync/indexeddb";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo } from "react";
import { api } from "./api.ts";
import { startFiles, stopFiles } from "./files.ts";
import { forgetGenerationCheck, startWithGeneration } from "./generation.tsx";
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
    // stockage indisponible (navigation privée) : on s'en passe
  }
}

/** Efface tout ce que Trameo garde sur l'appareil : documents, compte, préférences d'espace. */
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
  /** Après connexion ou inscription : relit la session. */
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
      if (error || !data) throw new Error("session indisponible");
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
      // Serveur injoignable : on continue avec le dernier compte connu sur cet appareil.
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
        // Un autre compte que celui de l'appareil : on ne mélange pas leurs copies locales.
        void forgetDevice().then(() => remember(freshUser));
      } else {
        remember(freshUser);
      }
    } else if (loggedOut && cachedUser()) {
      // Session expirée ou fermée ailleurs.
      void forgetDevice();
    }
  }, [freshUser, loggedOut]);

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
    await api.POST("/api/v1/auth/logout").catch(() => undefined);
    await forgetDevice();
    location.assign("/");
  }, []);

  const value = useMemo(() => ({ state, refresh, logout }), [state, refresh, logout]);
  return <SessionContext value={value}>{children}</SessionContext>;
}

export function useSession(): SessionContextValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession hors de SessionProvider");
  return value;
}

/** Le compte connecté (dans l'application, toujours défini). */
export function useUser(): User {
  const { state } = useSession();
  if (state.kind !== "user") throw new Error("aucun compte connecté");
  return state.user;
}

/** Message d'erreur de l'API (champ `detail`), avec une première lettre en majuscule. */
export function errorMessage(error: unknown, fallback = "Une erreur est survenue."): string {
  const detail =
    typeof error === "object" && error !== null && "detail" in error
      ? (error as { detail: unknown }).detail
      : null;
  const text =
    typeof detail === "string"
      ? detail
      : Array.isArray(detail)
        ? "Vérifiez les champs du formulaire."
        : fallback;
  return text.charAt(0).toUpperCase() + text.slice(1).replace(/([^.!?])$/, "$1.");
}
