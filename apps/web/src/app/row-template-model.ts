/** Row templates of databases (#19, #347, #433), without React: what the views use. */

import {
  type PageRecord,
  readTree,
  setDefaultTemplate,
  type TreeSnapshot,
  trashPage,
} from "@trameo/workspace";
import type * as Y from "yjs";
import { pageLabel } from "./labels.ts";

/** The template a database shows in its rows, if it is still a template outside the trash. */
export function contentTemplateOf(tree: TreeSnapshot, databaseId: string): string | null {
  const id = tree.get(databaseId)?.contentTemplate ?? null;
  if (id === null) return null;
  const template = tree.get(id);
  return template?.isTemplate && !tree.isInTrash(id) ? id : null;
}

/** What the template is used for by its database: confirmed before it is deleted. */
export function rowTemplateRoles(
  root: Y.Doc,
  template: PageRecord,
): { newRows: boolean; content: boolean } {
  const tree = readTree(root);
  const databaseId = template.parent;
  if (databaseId === null) return { newRows: false, content: false };
  return {
    newRows: tree.get(databaseId)?.defaultTemplate === template.id,
    content: contentTemplateOf(tree, databaseId) === template.id,
  };
}

/**
 * Moves a row template to the trash. The "Template of new rows" falls back to none; the
 * "Template content of rows" shows nothing while the template is in the trash, and comes
 * back with it when it is restored.
 */
export function deleteRowTemplate(root: Y.Doc, template: PageRecord): void {
  const databaseId = template.parent;
  root.transact(() => {
    if (databaseId !== null && readTree(root).get(databaseId)?.defaultTemplate === template.id) {
      setDefaultTemplate(root, databaseId, null);
    }
    trashPage(root, template.id);
  });
}

/** The row templates of each database outside the trash, databases sorted by title (#433). */
export function rowTemplateGroups(
  tree: TreeSnapshot,
): Array<{ database: PageRecord; templates: readonly PageRecord[] }> {
  return [...tree.pages.values()]
    .filter((page) => page.kind === "database" && !page.isTemplate && !tree.isInTrash(page.id))
    .map((database) => ({ database, templates: tree.rowTemplates(database.id) }))
    .filter((group) => group.templates.length > 0)
    .sort((a, b) => pageLabel(a.database.title).localeCompare(pageLabel(b.database.title)));
}
