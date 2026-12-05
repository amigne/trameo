/**
 * Local copies of the workspaces the account no longer reaches (#42): deleted by an
 * owner, or the account was removed from it or left it. They are erased from the device.
 */
import { deleteLocalDocuments, loadLocalDocument, localDocumentIds } from "@trameo/sync/indexeddb";
import { pagesOf, syncedOf } from "@trameo/workspace";

/** Ids of the workspaces in `before` that `after` no longer lists. */
export function lostWorkspaces(
  before: readonly { id: string; root_doc_id: string }[] | null,
  after: readonly { id: string }[],
): string[] {
  if (!before) return [];
  const kept = new Set(after.map((w) => w.id));
  return before.filter((w) => !kept.has(w.id)).map((w) => w.root_doc_id);
}

/** Erases the local tree of a workspace and the local copies of its pages. */
export async function forgetLocalWorkspace(account: string, rootDocId: string): Promise<void> {
  const local = new Set(await localDocumentIds(account));
  if (!local.has(rootDocId)) return;
  const root = await loadLocalDocument(account, rootDocId);
  const ids = [...pagesOf(root).keys(), ...syncedOf(root).keys()].filter((id) => local.has(id));
  root.destroy();
  await deleteLocalDocuments(account, [...ids, rootDocId]);
}
