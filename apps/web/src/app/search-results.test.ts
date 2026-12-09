import { createPage, createTemplate, readTree, setAliases, trashPage } from "@trameo/workspace";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  fold,
  linkMatches,
  localMatches,
  meaningResults,
  mergeResults,
  pathOf,
  splitMarks,
} from "./search-results.ts";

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

  it("finds a page by its aliases, after the titles", () => {
    const doc = new Y.Doc();
    const plan = createPage(doc, { title: "Plan de financement" });
    const titled = createPage(doc, { title: "Budget" });
    setAliases(doc, plan, ["Budget 2027", "Prévisions"]);
    const tree = readTree(doc);
    expect(localMatches(tree, "previsions").map((r) => r.id)).toEqual([plan]);
    expect(localMatches(tree, "budget").map((r) => r.id)).toEqual([titled, plan]);
  });

  it("offers a page by its alias, then by its title, for [[ links", () => {
    const doc = new Y.Doc();
    const plan = createPage(doc, { title: "Plan de financement" });
    const roadmap = createPage(doc, { title: "Roadmap" });
    setAliases(doc, plan, ["Feuille de route", "Budget", "Planning"]);
    const tree = readTree(doc);
    const names = (q: string) =>
      linkMatches(tree, q).map((m) => `${m.record.id === plan ? "plan" : "roadmap"}:${m.alias}`);
    // Only the alias matches: the alias first, the page under its title right after.
    expect(names("feuille")).toEqual(["plan:Feuille de route", "plan:null"]);
    // The title matches: it comes first, its matching aliases after it.
    expect(names("plan")).toEqual(["plan:null", "plan:Planning"]);
    expect(names("ro")).toEqual(["roadmap:null", "plan:Feuille de route", "plan:null"]);
    // No query: titles only.
    expect(linkMatches(tree, "").every((m) => m.alias === null)).toBe(true);
    expect(roadmap).toBeTruthy();
  });

  it("offers databases to link, without folders (#135)", () => {
    const doc = new Y.Doc();
    const page = createPage(doc, { title: "Tâches du jour" });
    const base = createPage(doc, { title: "Tâches", kind: "database" });
    createPage(doc, { title: "Tâches anciennes", kind: "folder" });
    const tree = readTree(doc);
    expect(linkMatches(tree, "taches").map((m) => m.record.id)).toEqual([base, page]);
  });

  it("lists the pages closest to the page being edited first, among equal matches (#180)", () => {
    const doc = new Y.Doc();
    const docs = createPage(doc, { title: "Docs" });
    const guide = createPage(doc, { title: "Guide", parent: docs });
    const here = createPage(doc, { title: "Setup notes", parent: guide });
    const child = createPage(doc, { title: "Installation", parent: here });
    const sibling = createPage(doc, { title: "Installation", parent: guide });
    const cousinParent = createPage(doc, { title: "Admin", parent: docs });
    const cousin = createPage(doc, { title: "Installation", parent: cousinParent });
    const far = createPage(doc, { title: "Installation" });
    const partial = createPage(doc, { title: "Installation steps", parent: guide });
    const tree = readTree(doc);
    const ids = (q: string, from: string | null) =>
      linkMatches(tree, q, 12, from).map((m) => m.record.id);
    // Exact titles first, closest first: child, sibling, cousin, then the top level.
    expect(ids("installation", here)).toEqual([child, sibling, cousin, far, partial]);
    // From elsewhere, the order changes with the place.
    expect(ids("installation", cousinParent)[0]).toBe(cousin);
    // The page being edited comes after the others.
    expect(ids("setup", child)).toEqual([here]);
    expect(ids("", here).at(-1)).toBe(here);
    expect(ids("", child)[0]).toBe(here);
    // Without a page, names only.
    expect(ids("installation", null).slice(0, 4).sort()).toEqual(
      [child, sibling, cousin, far].sort(),
    );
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

  it("lists pages found by meaning after the others, without repeating them", () => {
    const { tree, budget, exact, trashed } = setup();
    const listed = mergeResults(tree, "budget", null, { start: "\u0002", end: "\u0003" });
    const hit = (id: string, title: string) => ({
      id,
      title,
      icon: null,
      kind: "page",
      snippet: `passage of ${title}`,
    });
    const found = meaningResults(
      tree,
      [
        hit(exact, "Budget"),
        hit(trashed, "Budget ancien"),
        hit("elsewhere", "Comptes"),
        hit("elsewhere", "Comptes"),
      ],
      listed,
    );
    expect(found.map((r) => r.id)).toEqual(["elsewhere"]);
    expect(found[0]).toMatchObject({
      byMeaning: true,
      title: "Comptes",
      snippet: [{ text: "passage of Comptes", mark: false }],
    });
    expect(meaningResults(tree, null, listed)).toEqual([]);
    expect(meaningResults(tree, [hit(budget, "x")], [])[0]?.path).toBe("Projets / 2026");
  });
});
