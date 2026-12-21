/**
 * Synced strings that name a key of `Object.prototype` (#541): never taken for an entry of
 * a table, and instants a `Date` cannot hold are not read.
 */
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { runFormula } from "./formula.ts";
import { createPage, pagesOf, readTree } from "./index.ts";
import { timeOf } from "./time.ts";

const NAMES = Object.getOwnPropertyNames(Object.prototype);
const ctx = {
  prop: () => null,
  title: "",
  today: "2026-12-21",
  now: "2026-12-21T10:00Z",
};

describe("keys of Object.prototype (#541)", () => {
  it("are no formula functions nor units", () => {
    for (const name of NAMES) {
      const called = runFormula(`${name}()`, ctx);
      expect("error" in called && called.error.code, name).toBe("function");
      const between = runFormula(`dateBetween(today(), today(), "${name}")`, ctx);
      expect("error" in between && between.error.code, name).toBe("unit");
    }
  });

  it("are item kinds like any other", () => {
    const doc = new Y.Doc();
    const ids = NAMES.map((name) => {
      const id = createPage(doc, { title: name });
      pagesOf(doc).get(id)?.set("kind", name);
      return id;
    });
    const tree = readTree(doc);
    expect(ids.map((id) => tree.get(id)?.kind)).toEqual(NAMES.map((name) => name.slice(0, 32)));
  });
});

describe("instants of synced documents (#541)", () => {
  it("are numbers a Date can hold", () => {
    expect(timeOf(0)).toBe(0);
    expect(timeOf(Date.UTC(2026, 11, 21))).toBe(Date.UTC(2026, 11, 21));
    expect(timeOf(-8.64e15)).toBe(-8.64e15);
    for (const bad of [8.64e15 + 1, 1e300, Number.POSITIVE_INFINITY, Number.NaN, "1", null]) {
      expect(timeOf(bad)).toBeNull();
    }
  });

  it("out of range are not read from the tree", () => {
    const doc = new Y.Doc();
    const id = createPage(doc, { title: "Old" });
    const entry = pagesOf(doc).get(id);
    entry?.set("createdAt", 1e300);
    entry?.set("editedAt", Number.POSITIVE_INFINITY);
    entry?.set("trashedAt", -1e20);
    const page = readTree(doc).get(id);
    expect(page?.createdAt).toBe(0);
    expect(page?.editedAt).toBeNull();
    expect(page?.trashedAt).toBeNull();
  });
});
