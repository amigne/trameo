/**
 * Mentions de personnes côté application : l'hôte que l'éditeur interroge pour chercher un
 * membre de l'espace et suivre son nom. La liste vient de l'API des membres, mise en cache
 * par React Query.
 */
import { useQuery } from "@tanstack/react-query";
import type { PeopleHost, PersonRef } from "@trameo/editor";
import { useEffect, useMemo, useRef } from "react";
import { api } from "./api.ts";
import { errorMessage } from "./session.tsx";
import { useWorkspace } from "./workspace.tsx";

function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .trim();
}

function useMemberQuery(workspaceId: string | null) {
  return useQuery({
    // Clé propre : la fenêtre des membres relit sa liste à chaque ouverture, sans dépendre
    // de ce cache. Ici, la liste est relue à l'ouverture d'une page (`staleTime: 0`).
    queryKey: ["people", workspaceId],
    staleTime: 0,
    enabled: workspaceId !== null,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces/{workspace_id}/members", {
        params: { path: { workspace_id: workspaceId as string } },
      });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
}

/** Name shown for an account that is no longer a member (#23). */
export const FORMER_MEMBER = "Ancien membre";

export interface Members {
  /** Members of the workspace, by name; empty while loading. */
  readonly people: readonly PersonRef[];
  readonly loaded: boolean;
  /** Name of an account: a member's, or `FORMER_MEMBER` (once the list is loaded). */
  name(id: string): string;
}

/** Members of the current workspace, for person properties (#23). */
export function useMembers(): Members {
  const { info } = useWorkspace();
  const members = useMemberQuery(info?.id ?? null);
  return useMemo(() => {
    const people = (members.data ?? [])
      .map((m) => ({ id: m.user_id, name: m.name || m.email }))
      .sort((a, b) => a.name.localeCompare(b.name, "fr", { sensitivity: "base" }));
    const byId = new Map(people.map((p) => [p.id, p.name]));
    const loaded = members.data !== undefined;
    return {
      people,
      loaded,
      name: (id: string) => byId.get(id) ?? (loaded ? FORMER_MEMBER : "…"),
    };
  }, [members.data]);
}

/** L'hôte reste le même objet pour un espace donné : un nouvel hôte recréerait l'éditeur. */
export function usePeopleHost(): PeopleHost | null {
  const { info } = useWorkspace();
  const workspaceId = info?.id ?? null;
  const members = useMemberQuery(workspaceId);
  const current = useRef<readonly PersonRef[] | null>(null);
  current.current = members.data
    ? members.data.map((m) => ({ id: m.user_id, name: m.name || m.email }))
    : null;
  const listeners = useRef(new Set<() => void>());

  // biome-ignore lint/correctness/useExhaustiveDependencies: on prévient les mentions à chaque nouvelle liste.
  useEffect(() => {
    for (const listener of listeners.current) listener();
  }, [members.data]);

  return useMemo(() => {
    if (workspaceId === null) return null;
    return {
      ready: () => current.current !== null,
      search(query, limit = 10) {
        const q = fold(query);
        const scored: Array<[number, PersonRef]> = [];
        for (const person of current.current ?? []) {
          const name = fold(person.name);
          const rank =
            q === ""
              ? 1
              : name.startsWith(q) || name.split(/\s+/).some((w) => w.startsWith(q))
                ? 0
                : name.includes(q)
                  ? 1
                  : -1;
          if (rank >= 0) scored.push([rank, person]);
        }
        scored.sort((a, b) => a[0] - b[0] || a[1].name.localeCompare(b[1].name, "fr"));
        return scored.slice(0, limit).map(([, person]) => person);
      },
      get: (id) => current.current?.find((p) => p.id === id) ?? null,
      subscribe(listener) {
        listeners.current.add(listener);
        return () => listeners.current.delete(listener);
      },
    } satisfies PeopleHost;
  }, [workspaceId]);
}
