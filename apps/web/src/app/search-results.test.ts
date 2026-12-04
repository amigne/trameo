import { createPage, createTemplate, readTree, trashPage } from "@trameo/workspace";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { fold, localMatches, mergeResults, pathOf, splitMarks } from "./search-results.ts";

function setup() {
  const doc = new Y.Doc();
  const projets = createPage(doc, { title: "Projets" });
  const annee = createPage(doc, { title: "2026", parent: projets });
  const budget = createPage(doc, { title: "Budget prévisionnel", parent: annee });
  const exact = createPage(doc, { title: "Budget" });
  const other = createPage(doc, { title: "Notes de budget" });
  const trashed = createPage(doc, { title: "Budget ancien" });
  trashPage(doc, trashed);
  createTemplate(doc, "Budget type");
  return { tree: readTree(doc), projets, annee, budget, exact, other, trashed };
}

describe("search results", () => {
  it("folds accents and case", () => {
    expect(fold("Été Prévisionnel")).toBe("ete previsionnel");
  });

  it("finds titles holding every word, best first, without trash or templates", () => {
    const { tree, budget, exact, other } = setup();
    expect(localMatches(tree, "BUDGET").map((r) => r.id)).toEqual([exact, budget, other]);
    expect(localMatches(tree, "previ budg").map((r) => r.id)).toEqual([budget]);
    expect(localMatches(tree, " ! ")).toEqual([]);
  });

  it("gives the path of parents", () => {
    const { tree, budget, projets } = setup();
    expect(pathOf(tree, budget)).toBe("Projets / 2026");
    expect(pathOf(tree, projets)).toBe("");
  });

  it("splits highlighted pieces", () => {
    expect(
      splitMarks("Les \u0002maisons\u0003 de\n l'\u0002été\u0003", "\u0002", "\u0003"),
    ).toEqual([
      { text: "Les ", mark: false },
      { text: "maisons", mark: true },
      { text: " de l'", mark: false },
      { text: "été", mark: true },
    ]);
    expect(splitMarks("\u0002open", "\u0002", "\u0003")).toEqual([{ text: "open", mark: true }]);
  });

  it("puts server hits first, then local titles not returned", () => {
    const { tree, budget, exact, other, trashed } = setup();
    const marks = { start: "\u0002", end: "\u0003" };
    const results = mergeResults(
      tree,
      "budget",
      [
        {
          id: other,
          title: "old title",
          icon: null,
          kind: "page",
          snippet: "le \u0002budget\u0003",
        },
        { id: trashed, title: "Budget ancien", icon: null, kind: "page", snippet: "" },
        { id: "unknown", title: "Ailleurs", icon: null, kind: "page", snippet: "" },
      ],
      marks,
    );
    expect(results.map((r) => r.id)).toEqual([other, "unknown", exact, budget]);
    expect(results[0]?.title).toBe("Notes de budget");
    expect(results[0]?.snippet).toEqual([
      { text: "le ", mark: false },
      { text: "budget", mark: true },
    ]);
    expect(results[3]?.path).toBe("Projets / 2026");
    // Offline: local titles only.
    expect(mergeResults(tree, "budget", null, marks).map((r) => r.id)).toEqual([
      exact,
      budget,
      other,
    ]);
  });
});
