/**
 * The host of the button blocks of a page (#250): the state of each button for the reader,
 * a click and the wait for its run, the automations an owner can link. Without a network
 * (#246), a button whose automation the device knows runs it here as far as it can; the
 * run goes to the server when the network comes back, which continues it if needed.
 */

import type { Schemas } from "@trameo/api-client";
import type { ButtonAutomation, ButtonHost, ButtonOutcome, ButtonState } from "@trameo/editor";
import { useEffect, useMemo } from "react";
import type * as Y from "yjs";
import { api } from "./api.ts";
import { type EngineResult, runOnDevice, type Step, startsOnDevice } from "./automation-engine.ts";
import { DEVICE_ACTIONS, deviceActions } from "./device-actions.ts";
import { queueDeviceRun, sendDeviceRuns } from "./device-runs.ts";
import { t } from "./i18n.ts";
import { deviceName } from "./push.ts";
import { openWorkspaceSettings } from "./WorkspaceDialogs.tsx";

const FINISHED = new Set(["succeeded", "failed", "refused", "stopped"]);
const POLL_MS = 1000;
const MAX_WAIT_MS = 6 * 60_000;

type Listener = () => void;
type Definition = Schemas["ButtonDefinition"];
interface Known {
  state: ButtonState;
  definition: Definition | null;
}

// What a device remembers of a button, to run it without a network.
const cacheKey = (pageId: string, blockId: string) => `trameo.button:${pageId}:${blockId}`;

function remembered(pageId: string, blockId: string): Known | null {
  try {
    return JSON.parse(localStorage.getItem(cacheKey(pageId, blockId)) ?? "null") as Known | null;
  } catch {
    return null;
  }
}

export function createButtonHost(
  pageId: string,
  workspaceId: string,
  mayChoose: boolean,
  root: Y.Doc | null = null,
) {
  const listeners = new Set<Listener>();
  const states = new Map<string, ButtonState | null>();
  const definitions = new Map<string, Definition | null>();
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
        const state: ButtonState = {
          automationId: data.automation_id ?? null,
          name: data.name,
          canClick: data.can_click,
          reason: data.reason ?? null,
          canSeeLog: data.can_see_log,
          confirm: data.confirm,
        };
        states.set(blockId, state);
        definitions.set(blockId, data.definition ?? null);
        try {
          const known: Known = { state, definition: data.definition ?? null };
          localStorage.setItem(cacheKey(pageId, blockId), JSON.stringify(known));
        } catch {
          // Storage full: the button just will not run offline.
        }
        notify();
      }
    } catch {
      // Offline: the last known state stays.
    } finally {
      loading.delete(blockId);
    }
  };

  const loadAutomations = async () => {
    if (!mayChoose) return;
    try {
      const { data } = await api.GET("/api/v1/workspaces/{workspace_id}/automations", {
        params: { path: { workspace_id: workspaceId } },
      });
      if (data) {
        // Only those acting with the clicker's rights (#467), that this person manages.
        automations = data
          .filter((a) => a.button && a.can_manage)
          .map((a) => ({ id: a.id, name: a.name }));
        notify();
      }
    } catch {
      // Offline: no list.
    }
  };

  const wait = async (blockId: string, runId: string): Promise<ButtonOutcome> => {
    const started = Date.now();
    while (Date.now() - started < MAX_WAIT_MS) {
      const { data } = await api
        .GET("/api/v1/pages/{page_id}/buttons/{block_id}/runs/{run_id}", {
          params: { path: { page_id: pageId, block_id: blockId, run_id: runId } },
        })
        // The network dropped: the server goes on with the run, followed again when it is back.
        .catch(() => ({ data: undefined }));
      if (data && FINISHED.has(data.state)) {
        return data.state === "succeeded"
          ? { state: "done" }
          : { state: "failed", error: data.error ?? data.reason ?? data.state };
      }
      await new Promise((resolve) => setTimeout(resolve, POLL_MS));
    }
    return { state: "failed", error: t("The run is taking long; see its log later.") };
  };

  /** Whether the server answers. */
  const reached = async (blockId: string): Promise<boolean> => {
    try {
      await api.GET("/api/v1/pages/{page_id}/buttons/{block_id}", {
        params: { path: { page_id: pageId, block_id: blockId } },
      });
      return true;
    } catch {
      return false;
    }
  };

  /** A click without a network: the device runs what it can, the server the rest later. */
  const clickOffline = async (
    blockId: string,
    confirmed: string | null,
  ): Promise<ButtonOutcome> => {
    const state = states.get(blockId);
    if (!state || (state.confirm && confirmed !== state.automationId))
      return { state: "failed", error: t("The automation could not start.") };
    const definition = definitions.get(blockId);
    if (!root || !definition)
      return { state: "failed", error: t("This button needs the network.") };
    const allowed = new Set(definition.local_actions);
    const local = (action: string) => allowed.has(action) && DEVICE_ACTIONS.has(action);
    const steps = definition.steps as Step[];
    const trigger = { page_id: pageId, block_id: blockId, via: "button" };
    const startedAt = new Date().toISOString();
    let result: EngineResult;
    try {
      result = startsOnDevice(steps, definition.offline_mode, local)
        ? await runOnDevice(steps, trigger, deviceActions(root, allowed))
        : {
            finished: false,
            failed: false,
            error: null,
            log: [],
            cursor: [{ path: [], i: 0, attempts: 0 }],
            variables: { trigger, steps: {} },
          };
    } catch (error) {
      return { state: "failed", error: error instanceof Error ? error.message : String(error) };
    }
    queueDeviceRun(pageId, blockId, {
      id: crypto.randomUUID(),
      device: deviceName(),
      started_at: startedAt,
      definition_at: definition.updated_at,
      finished: result.finished,
      failed: result.failed,
      error: result.error,
      log: result.log,
      cursor: result.cursor,
      variables: result.variables,
    });
    // The network may be back already.
    void sendDeviceRuns();
    if (!result.finished) return { state: "queued" };
    return result.failed
      ? { state: "failed", error: result.error ?? t("The automation failed.") }
      : { state: "done" };
  };

  const host: ButtonHost & { refresh(): void; dispose(): void } = {
    automations: () => automations,
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    state(blockId) {
      if (!states.has(blockId)) {
        const known = remembered(pageId, blockId);
        // Remembered by an earlier version: whether it is a copy is not known.
        states.set(
          blockId,
          known ? { ...known.state, confirm: known.state.confirm ?? true } : null,
        );
        definitions.set(blockId, known?.definition ?? null);
        void load(blockId);
      }
      const state = states.get(blockId) ?? null;
      if (state?.canClick && !navigator.onLine && !(root && definitions.get(blockId)))
        return { ...state, canClick: false, reason: "offline" };
      return state;
    },
    reload(blockId) {
      void load(blockId);
    },
    async link(blockId, automationId) {
      try {
        const { error } = await api.PUT("/api/v1/pages/{page_id}/buttons/{block_id}/automation", {
          params: { path: { page_id: pageId, block_id: blockId } },
          body: { automation_id: automationId },
        });
        return !error;
      } catch {
        return false;
      }
    },
    async click(blockId, confirmed) {
      if (!navigator.onLine) return clickOffline(blockId, confirmed);
      // Asked before the click is sent: afterwards, nothing tells whether the server started
      // the run, and the device would do it a second time (#894).
      if (root && definitions.get(blockId) && !(await reached(blockId)))
        return clickOffline(blockId, confirmed);
      try {
        const { data, error } = await api.POST("/api/v1/pages/{page_id}/buttons/{block_id}/run", {
          params: {
            path: { page_id: pageId, block_id: blockId },
            query: confirmed ? { confirmed } : {},
          },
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
        return {
          state: "failed",
          error: t(
            "The network dropped: the automation may have run. Check before clicking again.",
          ),
        };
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
  mayChoose: boolean,
  root: Y.Doc | null = null,
): ButtonHost | null {
  const host = useMemo(
    () => (workspaceId ? createButtonHost(pageId, workspaceId, mayChoose, root) : null),
    [pageId, workspaceId, mayChoose, root],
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
