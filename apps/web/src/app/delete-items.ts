/**
 * Deleting items (#435). Every item goes to the trash at once; an empty one (see
 * `emptyCandidate`) is kept out of sight there and, once its documents are read loaded
 * and synced, erased for good when the Undo time of its message is over. Undo brings it
 * back as it was. An item that cannot be read in time stays in the trash.
 */
import {
  type EmptyCheck,
  emptyCandidate,
  emptyDocument,
  pagesOf,
  purgePage,
  restorePage,
  trashPage,
} from "@trameo/workspace";
import { useSyncExternalStore } from "react";
import * as Y from "yjs";
import { t } from "./i18n.ts";
import { holdDocument } from "./sync.ts";
import { notify } from "./toasts.tsx";

/** How long Undo is offered before an empty item is erased. */
export const ERASE_AFTER = 15_000;

let erasing: ReadonlySet<string> = new Set();
const listeners = new Set<() => void>();

function setErasing(add: readonly string[], remove: readonly string[]): void {
  const next = new Set(erasing);
  for (const id of add) next.add(id);
  for (const id of remove) next.delete(id);
  erasing = next;
  for (const listener of listeners) listener();
}

/** Items about to be erased: the trash does not show them. */
export function useErasing(): ReadonlySet<string> {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => erasing,
  );
}

async function readEmpty(check: EmptyCheck): Promise<boolean> {
  for (const document of check.documents) {
    let open: Awaited<ReturnType<typeof holdDocument>>;
    try {
      open = await holdDocument(document.id);
    } catch {
      return false;
    }
    try {
      // Not confirmed by the server: another device may have written into it.
      if (!open.synced || open.denied !== null || !emptyDocument(document, open.doc)) {
        return false;
      }
    } finally {
      open.release();
    }
  }
  return true;
}

/** Deletes items: empty ones for good after the Undo time, the others to the trash. */
export function deleteItems(root: Y.Doc, ids: Iterable<string>): void {
  const now = Date.now();
  const checks = new Map<string, EmptyCheck>();
  root.transact(() => {
    for (const id of ids) {
      if (!(pagesOf(root).get(id) instanceof Y.Map)) continue;
      const check = emptyCandidate(root, id);
      trashPage(root, id, now);
      if (check) checks.set(id, check);
    }
  });
  if (checks.size === 0) return;
  const candidates = [...checks.keys()];
  setErasing(candidates, []);
  void Promise.all(candidates.map((id) => readEmpty(checks.get(id) as EmptyCheck))).then(
    (results) => {
      const empty = candidates.filter((_, index) => results[index]);
      setErasing(
        [],
        candidates.filter((_, index) => !results[index]),
      );
      if (empty.length === 0) return;
      // Still in the trash from this deletion (not restored, nor trashed again since).
      const stillDeleted = (id: string) => {
        const entry = pagesOf(root).get(id);
        return entry instanceof Y.Map && entry.get("trashedAt") === now;
      };
      let undone = false;
      notify(t("{{count}} items deleted for good.", { count: empty.length }), "info", {
        duration: ERASE_AFTER,
        action: {
          label: t("Undo"),
          run: () => {
            undone = true;
            root.transact(() => {
              for (const id of empty) if (stillDeleted(id)) restorePage(root, id);
            });
            setErasing([], empty);
          },
        },
      });
      window.setTimeout(() => {
        if (undone) return;
        root.transact(() => {
          for (const id of empty) if (stillDeleted(id)) purgePage(root, id);
        });
        setErasing([], empty);
      }, ERASE_AFTER);
    },
  );
}
