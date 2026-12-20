import {
  createDatabase,
  createRowTemplate,
  readTree,
  restorePage,
  setContentTemplate,
  setDefaultTemplate,
} from "@trameo/workspace";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  contentTemplateOf,
  deleteRowTemplate,
  rowTemplateGroups,
  rowTemplateRoles,
} from "./row-template-model.ts";

function database(title = "Devices") {
  const root = new Y.Doc();
  const db = new Y.Doc();
  const databaseId = createDatabase(root, { title });
  const a = createRowTemplate(root, db, databaseId, "Laptop");
  const b = createRowTemplate(root, db, databaseId, "Server");
  return { root, db, databaseId, a, b };
}

describe("row templates", () => {
  it("tells what a template is used for", () => {
    const { root, databaseId, a, b } = database();
    setDefaultTemplate(root, databaseId, a);
    setContentTemplate(root, databaseId, b);
    const tree = readTree(root);
    expect(rowTemplateRoles(root, tree.get(a) as never)).toEqual({ newRows: true, content: false });
    expect(rowTemplateRoles(root, tree.get(b) as never)).toEqual({ newRows: false, content: true });
  });

  it("deletes the template of new rows: it falls back to none and stays so once restored", () => {
    const { root, databaseId, a } = database();
    setDefaultTemplate(root, databaseId, a);
    deleteRowTemplate(root, readTree(root).get(a) as never);
    let tree = readTree(root);
    expect(tree.isInTrash(a)).toBe(true);
    expect(tree.rowTemplates(databaseId).map((t) => t.id)).not.toContain(a);
    expect(tree.get(databaseId)?.defaultTemplate ?? null).toBeNull();
    restorePage(root, a);
    tree = readTree(root);
    expect(tree.rowTemplates(databaseId).map((t) => t.id)).toContain(a);
    expect(tree.get(databaseId)?.defaultTemplate ?? null).toBeNull();
  });

  it("deletes the template content of rows: shown again once restored", () => {
    const { root, databaseId, b } = database();
    setContentTemplate(root, databaseId, b);
    deleteRowTemplate(root, readTree(root).get(b) as never);
    expect(contentTemplateOf(readTree(root), databaseId)).toBeNull();
    restorePage(root, b);
    expect(contentTemplateOf(readTree(root), databaseId)).toBe(b);
  });

  it("lists the row templates by database on the Templates page", () => {
    const { root, databaseId, a, b } = database();
    const empty = createDatabase(root, { title: "Empty" });
    const groups = rowTemplateGroups(readTree(root));
    expect(groups.map((group) => group.database.id)).toEqual([databaseId]);
    expect(groups[0]?.templates.map((t) => t.id).sort()).toEqual([a, b].sort());
    expect(groups.map((group) => group.database.id)).not.toContain(empty);
  });
});
