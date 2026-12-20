import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  createColumn,
  createDatabase,
  createRowFromTemplate,
  createRowTemplate,
} from "./database.ts";
import { addOption, createProperty, PROP_PREFIX, setPropertyValue } from "./properties.ts";
import { pagesOf } from "./schema.ts";
import {
  createTemplate,
  MAX_TEMPLATE_DEPTH,
  setTemplateParent,
  templateChain,
} from "./templates.ts";
import { readTree } from "./tree.ts";

/** A workspace template "Shared" and a database whose row template inherits from it. */
function setup() {
  const root = new Y.Doc();
  const db = new Y.Doc();
  const databaseId = createDatabase(root, { title: "Systems" });
  const shared = createTemplate(root, "Shared");
  root.transact(() => (pagesOf(root).get(shared) as Y.Map<unknown>).set("icon", "🛠️"));

  // Workspace properties of the template.
  const owner = createProperty(root, "Owner", "text");
  const level = createProperty(root, "Criticality", "select");
  const high = addOption(root, level, "High");
  const cost = createProperty(root, "Cost", "text");
  const links = createProperty(root, "Linked", "relation");
  setPropertyValue(root, shared, owner, "IT team");
  setPropertyValue(root, shared, level, high);
  setPropertyValue(root, shared, cost, "12");
  setPropertyValue(root, shared, links, [databaseId]);

  // Columns: same name and type for Owner and Criticality (its option has another id),
  // another type for Cost, and the relation.
  const ownerColumn = createColumn(db, "owner", "text");
  const levelColumn = createColumn(db, "Criticality", "select");
  const highColumn = addOption(db, levelColumn, "High");
  const costColumn = createColumn(db, "Cost", "number");
  const linksColumn = createColumn(db, "Linked", "relation");
  const noteColumn = createColumn(db, "Note", "text");

  const rowTemplate = createRowTemplate(root, db, databaseId, "Server");
  setTemplateParent(root, readTree(root), rowTemplate, shared);
  return {
    root,
    db,
    databaseId,
    shared,
    rowTemplate,
    columns: { ownerColumn, levelColumn, highColumn, costColumn, linksColumn, noteColumn },
  };
}

const rowValue = (db: Y.Doc, row: string, column: string) =>
  (pagesOf(db).get(row) as Y.Map<unknown>).get(PROP_PREFIX + column);

describe("row templates inheriting from a template (#432)", () => {
  it("takes the attributes and the values matched by name from the parent", () => {
    const { root, db, databaseId, rowTemplate, columns } = setup();
    const row = createRowFromTemplate(root, db, databaseId, rowTemplate);
    expect(readTree(root).get(row)?.icon).toBe("🛠️");
    expect(rowValue(db, row, columns.ownerColumn)).toBe("IT team");
    expect(rowValue(db, row, columns.levelColumn)).toBe(columns.highColumn);
    // Another type, or a relation: not carried.
    expect(rowValue(db, row, columns.costColumn) ?? null).toBeNull();
    expect(rowValue(db, row, columns.linksColumn) ?? null).toBeNull();
    // The workspace properties are not set on the row itself.
    const entry = pagesOf(root).get(row) as Y.Map<unknown>;
    expect([...entry.keys()].filter((key) => key.startsWith(PROP_PREFIX))).toEqual([]);
  });

  it("lets the row template's own values win", () => {
    const { root, db, databaseId, rowTemplate, columns } = setup();
    setPropertyValue(db, rowTemplate, columns.ownerColumn, "Ops");
    setPropertyValue(db, rowTemplate, columns.noteColumn, "Check backups");
    const row = createRowFromTemplate(root, db, databaseId, rowTemplate);
    expect(rowValue(db, row, columns.ownerColumn)).toBe("Ops");
    expect(rowValue(db, row, columns.noteColumn)).toBe("Check backups");
    expect(rowValue(db, row, columns.levelColumn)).toBe(columns.highColumn);
  });

  it("inherits from another row template of the same database", () => {
    const { root, db, databaseId, columns } = setup();
    const base = createRowTemplate(root, db, databaseId, "Base");
    setPropertyValue(db, base, columns.noteColumn, "From base");
    const child = createRowTemplate(root, db, databaseId, "Child");
    setTemplateParent(root, readTree(root), child, base);
    const row = createRowFromTemplate(root, db, databaseId, child);
    expect(rowValue(db, row, columns.noteColumn)).toBe("From base");
  });

  it("follows a change of the parent in the next row", () => {
    const { root, db, databaseId, shared, rowTemplate, columns } = setup();
    const property = createProperty(root, "Note", "text");
    setPropertyValue(root, shared, property, "Updated in the parent");
    const row = createRowFromTemplate(root, db, databaseId, rowTemplate);
    expect(rowValue(db, row, columns.noteColumn)).toBe("Updated in the parent");
  });
});

describe("depth of a chain of templates (#525)", () => {
  it("stops at MAX_TEMPLATE_DEPTH and refuses a deeper parent", () => {
    const root = new Y.Doc();
    const ids = Array.from({ length: MAX_TEMPLATE_DEPTH + 1 }, (_, n) =>
      createTemplate(root, `T${n}`),
    );
    for (let n = 1; n < MAX_TEMPLATE_DEPTH; n++) {
      expect(setTemplateParent(root, readTree(root), ids[n] as string, ids[n - 1] as string)).toBe(
        true,
      );
    }
    const deepest = ids[MAX_TEMPLATE_DEPTH - 1] as string;
    expect(templateChain(readTree(root), deepest)).toHaveLength(MAX_TEMPLATE_DEPTH);
    // One more level would go past the bound.
    const last = ids[MAX_TEMPLATE_DEPTH] as string;
    expect(setTemplateParent(root, readTree(root), last, deepest)).toBe(false);
  });
});
