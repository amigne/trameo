/**
 * The host of the button blocks of a page (#250): the state of each button for the reader,
 * a click and the wait for its run, the automations an owner can link. Without a network,
 * buttons are disabled: running automations on the device comes with #246.
 */
import type { ButtonAutomation, ButtonHost, ButtonOutcome, ButtonState } from "@trameo/editor";
import { useEffect, useMemo } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { openWorkspaceSettings } from "./WorkspaceDialogs.tsx";

const FINISHED = new Set(["succeeded", "failed", "refused", "stopped"]);
const POLL_MS = 1000;
const MAX_WAIT_MS = 6 * 60_000;

type Listener = () => void;

export function createButtonHost(pageId: string, workspaceId: string, manages: boolean) {
  const listeners = new Set<Listener>();
  const states = new Map<string, ButtonState | null>();
  const loading = new Set<string>();
  let automations: readonly ButtonAutomation[] = [];
  const notify = () => {
    for (const listener of listeners) listener();
  };

  const load = async (blockId: string) => {
    if (loading.has(blockId)) return;
    loading.add(blockId);
    try {
      const { data } = await api.GET("/api/v1/pages/{page_id}/buttons/{block_id}", {
        params: { path: { page_id: pageId, block_id: blockId } },
      });
      if (data) {
        states.set(blockId, {
          automationId: data.automation_id ?? null,
          name: data.name,
          canClick: data.can_click,
          reason: data.reason ?? null,
          canSeeLog: data.can_see_log,
        });
        notify();
      }
    } catch {
      // Offline: the last known state stays.
    } finally {
      loading.delete(blockId);
    }
  };

  const loadAutomations = async () => {
    if (!manages) return;
    try {
      const { data } = await api.GET("/api/v1/workspaces/{workspace_id}/automations", {
        params: { path: { workspace_id: workspaceId } },
      });
      if (data) {
        automations = data.map((a) => ({ id: a.id, name: a.name }));
        notify();
      }
    } catch {
      // Offline: no list.
    }
  };

  const wait = async (blockId: string, runId: string): Promise<ButtonOutcome> => {
    const started = Date.now();
    while (Date.now() - started < MAX_WAIT_MS) {
      const { data } = await api.GET("/api/v1/pages/{page_id}/buttons/{block_id}/runs/{run_id}", {
        params: { path: { page_id: pageId, block_id: blockId, run_id: runId } },
      });
      if (data && FINISHED.has(data.state)) {
        return data.state === "succeeded"
          ? { state: "done" }
          : { state: "failed", error: data.error ?? data.reason ?? data.state };
      }
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    }
    return { state: "failed", error: t("The run is taking long; see its log later.") };
  };

  const host: ButtonHost & { refresh(): void; dispose(): void } = {
    automations: () => automations,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    state(blockId) {
      if (!states.has(blockId)) {
        states.set(blockId, null);
        void load(blockId);
      }
      const state = states.get(blockId) ?? null;
      if (state?.canClick && !navigator.onLine)
        return { ...state, canClick: false, reason: "offline" };
      return state;
    },
    reload(blockId) {
      void load(blockId);
    },
    async click(blockId) {
      try {
        const { data, error } = await api.POST("/api/v1/pages/{page_id}/buttons/{block_id}/run", {
          params: { path: { page_id: pageId, block_id: blockId } },
        });
        if (error || !data) {
          void load(blockId);
          return { state: "failed", error: t("The automation could not start.") };
        }
        if (FINISHED.has(data.state))
          return data.state === "succeeded"
            ? { state: "done" }
            : { state: "failed", error: data.error ?? data.reason ?? data.state };
        return await wait(blockId, data.id);
      } catch {
        return { state: "failed", error: t("This button needs the network.") };
      }
    },
    openLog(automationId) {
      openWorkspaceSettings({ tab: "automations", automationId });
    },
    refresh() {
      for (const blockId of [...states.keys()]) void load(blockId);
      void loadAutomations();
      notify();
    },
    dispose() {
      listeners.clear();
    },
  };
  void loadAutomations();
  return host;
}

/** The host of a page, refreshed when the network comes back. */
export function useButtonHost(
  pageId: string,
  workspaceId: string | null,
  manages: boolean,
): ButtonHost | null {
  const host = useMemo(
    () => (workspaceId ? createButtonHost(pageId, workspaceId, manages) : null),
    [pageId, workspaceId, manages],
  );
  useEffect(() => {
    if (!host) return;
    const refresh = () => host.refresh();
    window.addEventListener("online", refresh);
    window.addEventListener("offline", refresh);
    return () => {
      window.removeEventListener("online", refresh);
      window.removeEventListener("offline", refresh);
      host.dispose();
    };
  }, [host]);
  return host;
}
