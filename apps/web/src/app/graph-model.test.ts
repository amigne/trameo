import { createFolder, createPage, createTemplate, readTree, trashPage } from "@trameo/workspace";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { filterGraph, type GraphEdge, type GraphFilter, graphPages } from "./graph-model.ts";

function workspace() {
  const doc = new Y.Doc();
  const folder = createFolder(doc, { title: "Travel" });
  const a = createPage(doc, { title: "A", parent: folder });
  const b = createPage(doc, { title: "B", parent: folder });
  const c = createPage(doc, { title: "C" });
  const d = createPage(doc, { title: "D" });
  const lonely = createPage(doc, { title: "Lonely" });
  const trashed = createPage(doc, { title: "Trashed" });
  trashPage(doc, trashed);
  createTemplate(doc, "Template");
  return { tree: readTree(doc), folder, a, b, c, d, lonely, trashed };
}

const ALL: GraphFilter = {
  relations: true,
  isolated: false,
  folder: null,
  tag: null,
  centre: null,
  depth: 1,
};

describe("graph", () => {
  it("draws pages outside the trash, templates and folders", () => {
    const { tree, a, b, c, d, lonely } = workspace();
    const ids = graphPages(tree).map((page) => page.id);
    expect(new Set(ids)).toEqual(new Set([a, b, c, d, lonely]));
  });

  it("hides isolated pages unless asked, and draws one line per pair", () => {
    const { tree, a, b, c, lonely, trashed } = workspace();
    const edges: GraphEdge[] = [
      { source: a, target: b, kind: "content" },
      { source: b, target: a, kind: "relation" },
      { source: b, target: c, kind: "relation" },
      { source: c, target: trashed, kind: "content" },
    ];
    const pages = graphPages(tree);
    const shown = filterGraph(tree, pages, edges, ALL);
    expect(new Set(shown.nodes.map((page) => page.id))).toEqual(new Set([a, b, c]));
    expect(shown.edges).toHaveLength(2);
    const withIsolated = filterGraph(tree, pages, edges, { ...ALL, isolated: true });
    expect(withIsolated.nodes.map((page) => page.id)).toContain(lonely);
    const contentOnly = filterGraph(tree, pages, edges, { ...ALL, relations: false });
    expect(new Set(contentOnly.nodes.map((page) => page.id))).toEqual(new Set([a, b]));
  });

  it("keeps the most linked pages beyond the bound (#459)", () => {
    const { tree, a, b, c, d, lonely } = workspace();
    const edges: GraphEdge[] = [
      { source: a, target: b, kind: "content" },
      { source: b, target: c, kind: "content" },
      { source: b, target: d, kind: "content" },
      { source: c, target: d, kind: "content" },
    ];
    const pages = graphPages(tree);
    const all = filterGraph(tree, pages, edges, { ...ALL, isolated: true }, undefined, 10);
    expect(all.truncated).toBe(false);
    const two = filterGraph(tree, pages, edges, { ...ALL, isolated: true }, undefined, 2);
    expect(two.truncated).toBe(true);
    expect(new Set(two.nodes.map((page) => page.id))).toEqual(new Set([b, c]));
    expect(two.edges).toEqual([{ source: b, target: c, kind: "content" }]);
    // The centre stays, whatever its links.
    const around = filterGraph(
      tree,
      pages,
      edges,
      { ...ALL, isolated: true, centre: lonely, depth: 1 },
      undefined,
      1,
    );
    expect(around.nodes.map((page) => page.id)).toEqual([lonely]);
  });

  it("keeps the pages of a folder or a tag", () => {
    const { tree, folder, a, b, c } = workspace();
    const edges: GraphEdge[] = [
      { source: a, target: b, kind: "content" },
      { source: b, target: c, kind: "content" },
    ];
    const pages = graphPages(tree);
    const inFolder = filterGraph(tree, pages, edges, { ...ALL, folder });
    expect(new Set(inFolder.nodes.map((page) => page.id))).toEqual(new Set([a, b]));
    const tagged = filterGraph(tree, pages, edges, { ...ALL, tag: "t1", isolated: true }, (page) =>
      page.id === c ? ["t1"] : [],
    );
    expect(tagged.nodes.map((page) => page.id)).toEqual([c]);
  });

  it("centres on a page to a chosen depth", () => {
    const { tree, a, b, c, d, lonely } = workspace();
    const edges: GraphEdge[] = [
      { source: a, target: b, kind: "content" },
      { source: c, target: b, kind: "content" },
      { source: c, target: d, kind: "content" },
    ];
    const pages = graphPages(tree);
    const one = filterGraph(tree, pages, edges, { ...ALL, centre: b, depth: 1 });
    expect(new Set(one.nodes.map((page) => page.id))).toEqual(new Set([a, b, c]));
    const two = filterGraph(tree, pages, edges, { ...ALL, centre: b, depth: 2 });
    expect(new Set(two.nodes.map((page) => page.id))).toEqual(new Set([a, b, c, d]));
    const alone = filterGraph(tree, pages, edges, { ...ALL, centre: lonely, depth: 3 });
    expect(alone.nodes.map((page) => page.id)).toEqual([lonely]);
  });
});
