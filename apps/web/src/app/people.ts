/**
 * People mentions in the application: the host the editor asks to look for a member of
 * the workspace and follow their name. The list comes from the members API, cached by
 * React Query.
 */

import { useQuery } from "@tanstack/react-query";
import type { PeopleHost, PersonRef } from "@trameo/editor";
import { collator } from "@trameo/i18n";
import { useEffect, useMemo, useRef } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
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
    // Own key: the members window reads its list again on each opening, without depending
    // on this cache. Here, the list is read again when a page opens (`staleTime: 0`).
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
export function formerMember(): string {
  return t("Former member");
}

export interface Members {
  /** Members of the workspace, by name; empty while loading. */
  readonly people: readonly PersonRef[];
  readonly loaded: boolean;
  /** Name of an account: a member's, or `formerMember()` (once the list is loaded). */
  name(id: string): string;
}

/** Members of the current workspace, for person properties (#23). */
export function useMembers(): Members {
  const { info } = useWorkspace();
  const members = useMemberQuery(info?.id ?? null);
  return useMemo(() => {
    const people = (members.data ?? [])
      .map((m) => ({ id: m.user_id, name: m.name || m.email }))
      .sort((a, b) => collator({ sensitivity: "base" }).compare(a.name, b.name));
    const byId = new Map(people.map((p) => [p.id, p.name]));
    const loaded = members.data !== undefined;
    return {
      people,
      loaded,
      name: (id: string) => byId.get(id) ?? (loaded ? formerMember() : "…"),
    };
  }, [members.data]);
}

/** The host stays the same object for a given workspace: a new host would create the editor again. */
export function usePeopleHost(): PeopleHost | null {
  const { info } = useWorkspace();
  const workspaceId = info?.id ?? null;
  const members = useMemberQuery(workspaceId);
  const current = useRef<readonly PersonRef[] | null>(null);
  current.current = members.data
    ? members.data.map((m) => ({ id: m.user_id, name: m.name || m.email }))
    : null;
  const listeners = useRef(new Set<() => void>());

  // biome-ignore lint/correctness/useExhaustiveDependencies: mentions are notified on every new list.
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
        scored.sort((a, b) => a[0] - b[0] || collator().compare(a[1].name, b[1].name));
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
