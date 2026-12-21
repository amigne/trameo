/**
 * Deleting items (#435, #460). Every item goes to the trash at once. An empty one (see
 * `emptyCandidate`) is also marked to be erased once the Undo time of its message is over
 * (`eraseAt`, in the workspace's document): the trash does not show it, and Undo brings it
 * back as it was.
 *
 * The erase is completed by any device of a member who may write, once the time is over:
 * by the one that deleted the item, at the end of the Undo time, or later, at the next
 * start, or once back online. Its documents are read again first (loaded and synced): an
 * item found not empty loses its mark and stays in the trash; an item that cannot be read
 * yet (offline) keeps it, until it can be.
 */
import {
  clearErasure,
  type EmptyCheck,
  ERASE_AFTER,
  emptyCandidate,
  emptyDocument,
  erasureOf,
  markErasure,
  pagesOf,
  pendingErasures,
  purgePage,
  restorePage,
  trashPage,
} from "@trameo/workspace";
import { useEffect } from "react";
import * as Y from "yjs";
import { t } from "./i18n.ts";
import { holdDocument, useConnectionStatus } from "./sync.ts";
import { notify } from "./toasts.tsx";

type Emptiness = "empty" | "not empty" | "unknown";

async function readEmpty(check: EmptyCheck): Promise<Emptiness> {
  for (const document of check.documents) {
    let open: Awaited<ReturnType<typeof holdDocument>>;
    try {
      open = await holdDocument(document.id);
    } catch {
      return "unknown";
    }
    try {
      if (open.denied !== null) return "not empty";
      // Not confirmed by the server: another device may have written into it.
      if (!open.synced) return "unknown";
      if (!emptyDocument(document, open.doc)) return "not empty";
    } finally {
      open.release();
    }
  }
  return "empty";
}

/** What the item is now: still empty, or not; its documents read when the root allows. */
async function emptinessOf(root: Y.Doc, id: string): Promise<Emptiness> {
  const check = emptyCandidate(root, id);
  return check ? readEmpty(check) : "not empty";
}

/** Items of this device whose erase is already scheduled (with their message). */
const scheduled = new Set<string>();

/** Deletes items: empty ones for good after the Undo time, the others to the trash. */
export function deleteItems(root: Y.Doc, ids: Iterable<string>): void {
  const now = Date.now();
  const eraseAt = now + ERASE_AFTER;
  const checks = new Map<string, EmptyCheck>();
  root.transact(() => {
    for (const id of ids) {
      if (!(pagesOf(root).get(id) instanceof Y.Map)) continue;
      const check = emptyCandidate(root, id);
      trashPage(root, id, now);
      if (check) {
        markErasure(root, id, eraseAt);
        checks.set(id, check);
      }
    }
  });
  if (checks.size === 0) return;
  const candidates = [...checks.keys()];
  for (const id of candidates) scheduled.add(id);
  void Promise.all(candidates.map((id) => readEmpty(checks.get(id) as EmptyCheck))).then(
    (results) => {
      const empty = candidates.filter((_, index) => results[index] === "empty");
      root.transact(() => {
        candidates.forEach((id, index) => {
          if (results[index] === "not empty" && erasureOf(root, id) === eraseAt) {
            clearErasure(root, id);
          }
        });
      });
      // Not read yet: the erase is completed later, once its documents can be read.
      for (const id of candidates) if (!empty.includes(id)) scheduled.delete(id);
      if (empty.length === 0) return;
      // Still marked by this deletion (not restored, nor deleted again since).
      const stillMarked = (id: string) => erasureOf(root, id) === eraseAt;
      let undone = false;
      notify(t("{{count}} items deleted for good.", { count: empty.length }), "info", {
        duration: ERASE_AFTER,
        action: {
          label: t("Undo"),
          run: () => {
            undone = true;
            root.transact(() => {
              for (const id of empty) if (stillMarked(id)) restorePage(root, id);
            });
            for (const id of empty) scheduled.delete(id);
          },
        },
      });
      window.setTimeout(
        () => {
          for (const id of empty) scheduled.delete(id);
          if (undone) return;
          root.transact(() => {
            for (const id of empty) if (stillMarked(id)) purgePage(root, id);
          });
        },
        Math.max(0, eraseAt - Date.now()),
      );
    },
  );
}

/**
 * Completes the erases whose time is over and that no message of this device handles:
 * deleted on another device, before a reload, or offline. Each item is read again first.
 */
export async function completeErasures(root: Y.Doc, now = Date.now()): Promise<void> {
  const due = pendingErasures(root).filter(
    (pending) => pending.eraseAt <= now && !scheduled.has(pending.id),
  );
  for (const { id, eraseAt } of due) {
    scheduled.add(id);
    try {
      const emptiness = await emptinessOf(root, id);
      // Restored, or deleted again, while it was read.
      if (erasureOf(root, id) !== eraseAt) continue;
      if (emptiness === "empty") purgePage(root, id);
      else if (emptiness === "not empty") clearErasure(root, id);
    } finally {
      scheduled.delete(id);
    }
  }
}

/** How long before trying again an erase whose item could not be read. */
const RETRY_AFTER = 60_000;

/**
 * Completes the pending erases of a workspace while it is open and online: at once, when
 * the next Undo time is over, and again a minute later for an item that could not be read.
 */
export function useErasures(root: Y.Doc | null, canWrite: boolean, settled: boolean): void {
  const connection = useConnectionStatus();
  useEffect(() => {
    if (!root || !canWrite || !settled || connection !== "online") return;
    let stopped = false;
    let timer: number | undefined;
    let at = Number.POSITIVE_INFINITY;
    let retryFrom = 0;
    const schedule = () => {
      const now = Date.now();
      let next = Number.POSITIVE_INFINITY;
      for (const pending of pendingErasures(root)) {
        if (scheduled.has(pending.id)) continue;
        next = Math.min(next, Math.max(pending.eraseAt, retryFrom));
      }
      if (next >= at) return;
      window.clearTimeout(timer);
      at = next;
      timer = window.setTimeout(run, Math.max(next - now, 0));
    };
    const run = () => {
      at = Number.POSITIVE_INFINITY;
      const now = Date.now();
      void completeErasures(root, now).finally(() => {
        if (stopped) return;
        // What is still due could not be read: not before a minute.
        retryFrom = now + RETRY_AFTER;
        schedule();
      });
    };
    schedule();
    // A deletion on another device brings a new mark.
    root.on("update", schedule);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
      root.off("update", schedule);
    };
  }, [root, canWrite, settled, connection]);
}
