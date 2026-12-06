/**
 * "Duplicate" (#44): the root entries are copied in `@trameo/workspace` (`duplicateItem`),
 * then the content of each copied page and the document of each copied database, document
 * to document.
 */
import {
  copyDatabaseDocument,
  copyPageContent,
  type Duplication,
  duplicateItem,
} from "@trameo/workspace";
import type * as Y from "yjs";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { holdDocument } from "./sync.ts";
import { notify } from "./toasts.tsx";
import { setExpanded } from "./ui-state.ts";

/** Documents copied at the same time. */
const PARALLEL = 4;

/** Copies one document into its copy. False: the original was not available. */
async function copyDocument(
  fromId: string,
  toId: string,
  copy: (from: Y.Doc, to: Y.Doc) => void,
): Promise<boolean> {
  const [from, to] = await Promise.all([holdDocument(fromId), holdDocument(toId)]);
  try {
    // Never loaded on this device and not received: nothing to copy from.
    if (!from.synced && from.doc.store.clients.size === 0) return false;
    copy(from.doc, to.doc);
    return true;
  } finally {
    from.release();
    to.release();
  }
}

/** Copies the documents of a duplication; resolves to the number of documents missed. */
export async function copyDocuments(duplication: Duplication): Promise<number> {
  const { copies } = duplication;
  const tasks = [
    ...duplication.pages.map(
      (id) => () =>
        copyDocument(id, copies.get(id) as string, (from, to) => copyPageContent(from, to, copies)),
    ),
    ...duplication.databases.map(
      (id) => () =>
        copyDocument(id, copies.get(id) as string, (from, to) =>
          copyDatabaseDocument(from, to, copies),
        ),
    ),
    ...(duplication.rowOf === null
      ? []
      : [
          () =>
            copyDocument(duplication.rowOf as string, duplication.rowOf as string, (db) =>
              copyDatabaseDocument(db, db, copies),
            ),
        ]),
  ];
  let missed = 0;
  let next = 0;
  const worker = async () => {
    while (next < tasks.length) {
      const task = tasks[next++];
      if (!task) continue;
      try {
        if (!(await task())) missed++;
      } catch {
        missed++;
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(PARALLEL, tasks.length) }, worker));
  return missed;
}

/** Duplicates a page or a database next to it, copies its documents, then opens the copy. */
export async function duplicateAndOpen(
  root: Y.Doc,
  id: string,
  withChildren = false,
): Promise<void> {
  let duplication: Duplication;
  try {
    duplication = duplicateItem(root, id, { withChildren });
  } catch (error) {
    notify(
      t("Not duplicated: {{error}}", { error: error instanceof Error ? error.message : error }),
      "error",
    );
    return;
  }
  const missed = await copyDocuments(duplication);
  if (withChildren) setExpanded(duplication.id, true);
  navigateToPage(duplication.id);
  notify(
    missed === 0
      ? t("Duplicated.")
      : t("Duplicated, but some content could not be copied: it is not available on this device."),
    missed === 0 ? "info" : "error",
  );
}
