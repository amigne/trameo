/**
 * Runs made on this device without a network (#246), kept until the server has them: sent
 * when the network comes back (and at start). The server records each once, whatever
 * the number of tries: the device chose its id.
 */
import type { Schemas } from "@trameo/api-client";
import { api } from "./api.ts";

const KEY = "trameo.deviceRuns";

export type DeviceRun = Schemas["DeviceRunIn"];
interface Pending {
  pageId: string;
  blockId: string;
  run: DeviceRun;
  /** Answers "not found" so far: the page may not have reached the server yet. */
  missing?: number;
}

// After this many "not found", the button is taken as gone.
const MAX_MISSING = 20;
// Sync sends the device's changes first (the page with the button, what the run made).
const AFTER_RECONNECT_MS = 3000;
const RETRY_MS = 30_000;

function pending(): Pending[] {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(raw) ? raw : [];
  } catch {
    return [];
  }
}

function keep(list: Pending[]) {
  localStorage.setItem(KEY, JSON.stringify(list));
}

export function queueDeviceRun(pageId: string, blockId: string, run: DeviceRun) {
  keep([...pending(), { pageId, blockId, run }]);
}

export function pendingDeviceRuns(): number {
  return pending().length;
}

let sending: Promise<void> | null = null;

/** Sends the runs waiting; those the server answered (recorded or refused) are let go. */
export function sendDeviceRuns(): Promise<void> {
  sending ??= (async () => {
    // Started after `sending` is set (an empty queue would otherwise end before).
    await Promise.resolve();
    try {
      for (const item of pending()) {
        let status: number;
        try {
          const { response } = await api.POST(
            "/api/v1/pages/{page_id}/buttons/{block_id}/device-runs",
            {
              params: { path: { page_id: item.pageId, block_id: item.blockId } },
              body: item.run,
            },
          );
          status = response.status;
        } catch {
          return; // Still no network.
        }
        const missing = status === 404 ? (item.missing ?? 0) + 1 : 0;
        // Signed out, busy, a server error, or a page not there yet: tried again later. Any
        // other answer (recorded, refused) is final.
        const later =
          status >= 500 ||
          [401, 408, 429].includes(status) ||
          (status === 404 && missing < MAX_MISSING);
        const others = pending().filter((p) => p.run.id !== item.run.id);
        keep(later ? [...others, { ...item, missing }] : others);
      }
    } finally {
      sending = null;
    }
  })();
  return sending;
}

export function startDeviceRuns() {
  window.addEventListener("online", () => {
    setTimeout(() => void sendDeviceRuns(), AFTER_RECONNECT_MS);
  });
  setInterval(() => {
    if (navigator.onLine && pending().length > 0) void sendDeviceRuns();
  }, RETRY_MS);
  if (navigator.onLine) setTimeout(() => void sendDeviceRuns(), AFTER_RECONNECT_MS);
}
