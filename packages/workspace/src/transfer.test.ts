import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createColumn, createDatabase } from "./database.ts";
import { createPage } from "./ops.ts";
import {
  addOption,
  createProperty,
  readProperties,
  setPropertyValue,
  setRequired,
} from "./properties.ts";
import {
  clearSource,
  copyDefinition,
  isSilent,
  missingAfter,
  planMove,
  valuesIn,
  writeDestination,
} from "./transfer.ts";

function setup() {
  const root = new Y.Doc();
  const db = new Y.Doc();
  createDatabase(root, { title: "Tâches" });
  const page = createPage(root, { title: "Note" });
  return { root, db, page };
}

function plan(from: Y.Doc, to: Y.Doc, page: string) {
  return planMove(readProperties(from), valuesIn(from, page), readProperties(to));
}

describe("moves in and out of databases", () => {
  it("transfers a workspace property taken as a column without question", () => {
    const { root, db, page } = setup();
    const due = createProperty(root, "Échéance", "date");
    setPropertyValue(root, page, due, { start: "2026-12-24" });
    expect(copyDefinition(root, db, due, "always")).toBe(true);
    expect(readProperties(db).get(due)?.display).toBe("always");

    const p = plan(root, db, page);
    expect(isSilent(p)).toBe(true);
    writeDestination(root, db, page, p);
    clearSource(root, page);
    expect(valuesIn(db, page).get(due)).toEqual({ start: "2026-12-24" });
    expect(valuesIn(root, page).size).toBe(0);
  });

  it("suggests a match by name and type, and maps the choices by name", () => {
    const { root, db, page } = setup();
    const status = createProperty(root, "Statut", "select");
    const done = addOption(root, status, "Fait");
    setPropertyValue(root, page, status, done);
    const column = createColumn(db, "statut", "select");
    const fait = addOption(db, column, "fait");

    const p = plan(root, db, page);
    expect(p.matches.map((m) => m.to.id)).toEqual([column]);
    expect(isSilent(p)).toBe(false);
    writeDestination(root, db, page, p);
    expect(valuesIn(db, page).get(column)).toBe(fait);

    // Refused: nothing is written.
    const other = new Y.Doc();
    const again = createColumn(other, "Statut", "select");
    writeDestination(root, other, page, plan(root, other, page), { refused: new Set([status]) });
    expect(valuesIn(other, page).has(again)).toBe(false);
  });

  it("creates a lost property in the destination with its choices", () => {
    const { root, db, page } = setup();
    createColumn(db, "Note", "number");
    const tags = createProperty(root, "Note", "multiSelect");
    const a = addOption(root, tags, "A");
    const b = addOption(root, tags, "B");
    setPropertyValue(root, page, tags, [a, b]);

    const p = plan(root, db, page);
    expect(p.losses.map((l) => l.property.name)).toEqual(["Note"]);
    writeDestination(root, db, page, p, { created: new Set([tags]) }, "always");
    const created = readProperties(db).get(tags);
    expect(created?.name).toBe("Note (2)");
    expect(created?.options.map((o) => o.name)).toEqual(["A", "B"]);
    expect(valuesIn(db, page).get(tags)).toEqual([a, b]);
  });

  it("asks the required columns and accepts their values", () => {
    const { root, db, page } = setup();
    const owner = createColumn(db, "Responsable", "text");
    setRequired(db, owner, true);
    const p = plan(root, db, page);
    expect(p.missing.map((c) => c.id)).toEqual([owner]);
    const values = new Map([[owner, "Yann"]]);
    expect(missingAfter(p, readProperties(db), { values })).toEqual([]);
    writeDestination(root, db, page, p, { values });
    expect(valuesIn(db, page).get(owner)).toBe("Yann");
    setRequired(db, owner, false);
    expect(readProperties(db).get(owner)?.required).toBe(false);
  });

  it("adds a missing choice to a same-id column", () => {
    const { root, db, page } = setup();
    const status = createProperty(root, "Statut", "select");
    copyDefinition(root, db, status);
    const late = addOption(root, status, "Bloqué");
    setPropertyValue(root, page, status, late);
    writeDestination(root, db, page, plan(root, db, page));
    expect(valuesIn(db, page).get(status)).toBe(late);
    expect(
      readProperties(db)
        .get(status)
        ?.options.map((o) => o.name),
    ).toEqual(["Bloqué"]);
  });
});
