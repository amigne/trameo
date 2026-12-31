import { generateKeyBetween } from "fractional-indexing";
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  createPage,
  emptyTrash,
  type MoveTarget,
  movePage,
  movePages,
  pagesOf,
  readTree,
  trashPage,
} from "./index.ts";
import type { PageEntry } from "./schema.ts";

/** 5,000 pages: 50 branches of 100 pages, each a chain 10 deep with 8 pages under each link
 * (and one more under the top).
 * Written straight into the document: `createPage` reads the tree on each call. */
function large(): { doc: Y.Doc; branches: string[]; leaves: string[] } {
  const doc = new Y.Doc();
  const branches: string[] = [];
  const leaves: string[] = [];
  let next = 0;
  const add = (parent: string | null, title: string): string => {
    const id = `00000000-0000-4000-8000-${String(next++).padStart(12, "0")}`;
    const page: PageEntry = new Y.Map();
    page.set("kind", "page");
    page.set("parent", parent);
    page.set("order", generateKeyBetween(null, null));
    page.set("title", new Y.Text(title));
    page.set("icon", null);
    page.set("trashedAt", null);
    page.set("createdAt", 0);
    pagesOf(doc).set(id, page);
    return id;
  };
  doc.transact(() => {
    for (let b = 0; b < 50; b++) {
      const top = add(null, `Branch ${b}`);
      branches.push(top);
      leaves.push(add(top, "Extra"));
      let link = top;
      for (let depth = 0; depth < 11; depth++) {
        for (let i = 0; i < 8; i++) leaves.push(add(link, `${depth}.${i}`));
        if (depth < 10) link = add(link, `Level ${depth}`);
      }
    }
  });
  return { doc, branches, leaves };
}

function timed(run: () => void): number {
  const start = performance.now();
  run();
  return performance.now() - start;
}

/** The moves of 0.3.0, one tree read per page: the reference for the result. */
function movePagesOneByOne(doc: Y.Doc, ids: readonly string[], target: MoveTarget): string[] {
  const moving = new Set(ids);
  const others = readTree(doc)
    .children(target.parent)
    .filter((page) => !moving.has(page.id));
  let previous: string | null =
    target.index > 0 ? (others[target.index - 1]?.id ?? others.at(-1)?.id ?? null) : null;
  const moved: string[] = [];
  for (const id of ids) {
    const siblings = readTree(doc)
      .children(target.parent)
      .filter((page) => page.id !== id);
    const at = previous === null ? 0 : siblings.findIndex((page) => page.id === previous) + 1;
    if (!movePage(doc, id, { parent: target.parent, index: at })) continue;
    moved.push(id);
    previous = id;
  }
  return moved;
}

function copy(doc: Y.Doc): Y.Doc {
  const other = new Y.Doc();
  Y.applyUpdate(other, Y.encodeStateAsUpdate(doc));
  return other;
}

function orders(doc: Y.Doc, parent: string | null): string[] {
  return readTree(doc)
    .children(parent)
    .map((page) => page.title);
}

/** What building the tree takes on an ordinary machine. */
const BUILDING_MS = 100;

/** The large tree, and how many times slower than an ordinary machine this one built it. */
function timedLarge() {
  let built: ReturnType<typeof large> | undefined;
  const took = timed(() => (built = large()));
  if (!built) throw new Error("no tree");
  return { ...built, slowness: Math.max(1, took / BUILDING_MS) };
}

// The bounds catch a quadratic walk (tens of seconds at 5,000 pages). They follow the speed
// of the machine: a CI runner may be ten times slower than another.
describe("large trees (#552)", { timeout: 120_000 }, () => {
  it("lists and empties a large trash quickly", () => {
    const { doc, branches, slowness } = timedLarge();
    for (const branch of branches) trashPage(doc, branch);
    const tree = readTree(doc);
    expect(tree.trash).toHaveLength(50);
    // The trash view counts the subpages of each row on every render.
    let counted = 0;
    const listing = timed(() => {
      for (const page of tree.trash) counted += tree.subtree(page.id).length - 1;
    });
    expect(counted).toBe(4950);
    expect(listing).toBeLessThan(400 * slowness);
    let removed: string[] = [];
    expect(timed(() => (removed = emptyTrash(doc)))).toBeLessThan(2000 * slowness);
    expect(removed).toHaveLength(5000);
    expect(readTree(doc).pages.size).toBe(0);
  });

  it("knows what lies under a trashed page", () => {
    const { doc, branches } = large();
    const [first] = branches;
    if (!first) throw new Error("no branch");
    trashPage(doc, first);
    const tree = readTree(doc);
    const under = tree.subtree(first);
    expect(under).toHaveLength(100);
    expect(under.every((id) => tree.isInTrash(id))).toBe(true);
    expect(tree.isInTrash(branches[1] ?? "")).toBe(false);
    expect(tree.subtree("missing")).toEqual([]);
  });

  it("moves many pages at once quickly", () => {
    const { doc, leaves, slowness } = timedLarge();
    const target = createPage(doc, { title: "Target" });
    for (let i = 0; i < 20; i++) createPage(doc, { parent: target, title: `Kept ${i}` });
    const ids = leaves.slice(0, 400);
    let moved: string[] = [];
    const took = timed(() => (moved = movePages(doc, ids, { parent: target, index: 5 })));
    expect(moved).toEqual(ids);
    const tree = readTree(doc);
    expect(
      tree
        .children(target)
        .slice(5, 405)
        .map((page) => page.id),
    ).toEqual(ids);
    expect(took).toBeLessThan(4000 * slowness);
  });

  it("moves many pages as one by one", () => {
    const doc = new Y.Doc();
    const source = createPage(doc, { title: "Source" });
    const target = createPage(doc, { title: "Target" });
    const ids = Array.from({ length: 30 }, (_, i) =>
      createPage(doc, { parent: source, title: `S${i}` }),
    );
    for (let i = 0; i < 10; i++) createPage(doc, { parent: target, title: `Kept ${i}` });
    const picked = [...ids.slice(10, 20), ...ids.slice(0, 5)];
    for (const index of [0, 3, 10, 99]) {
      const ours = copy(doc);
      const theirs = copy(doc);
      expect(movePages(ours, picked, { parent: target, index })).toEqual(
        movePagesOneByOne(theirs, picked, { parent: target, index }),
      );
      expect(orders(ours, target)).toEqual(orders(theirs, target));
      expect(orders(ours, source)).toEqual(orders(theirs, source));
    }
  });

  it("moves pages within their own parent as before", () => {
    const doc = new Y.Doc();
    const parent = createPage(doc, { title: "P" });
    const ids = Array.from({ length: 8 }, (_, i) => createPage(doc, { parent, title: `${i}` }));
    const picked = [ids[6], ids[1], ids[4]].filter((id): id is string => id !== undefined);
    for (const index of [0, 2, 5]) {
      const ours = copy(doc);
      const theirs = copy(doc);
      expect(movePages(ours, picked, { parent, index })).toEqual(
        movePagesOneByOne(theirs, picked, { parent, index }),
      );
      expect(orders(ours, parent)).toEqual(orders(theirs, parent));
    }
  });
});
