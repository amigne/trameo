// @vitest-environment happy-dom
/**
 * Erases of empty items completed later (#460): after a reload, on another device, or once
 * back online. The item is read again first; one found written keeps to the trash.
 */
import {
  createPage,
  erasureOf,
  markErasure,
  pagesOf,
  pendingErasures,
  restorePage,
  trashPage,
} from "@trameo/workspace";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as Y from "yjs";

interface Held {
  synced: boolean;
  denied: string | null;
  doc: Y.Doc;
}

const documents = new Map<string, Held | Error>();

vi.mock("./sync.ts", () => ({
  holdDocument: async (id: string) => {
    const held = documents.get(id) ?? { synced: true, denied: null, doc: new Y.Doc() };
    if (held instanceof Error) throw held;
    return { ...held, release: () => {} };
  },
  useConnectionStatus: () => "online",
}));
vi.mock("./toasts.tsx", () => ({ notify: () => {} }));

const { completeErasures } = await import("./delete-items.ts");

function written(): Y.Doc {
  const doc = new Y.Doc();
  const text = new Y.XmlText();
  text.insert(0, "Kept");
  const paragraph = new Y.XmlElement("paragraph");
  paragraph.insert(0, [text]);
  doc.getXmlFragment("content").insert(0, [paragraph]);
  return doc;
}

function deleted(root: Y.Doc, at: number): string {
  const id = createPage(root, {});
  trashPage(root, id, at - 15_000);
  markErasure(root, id, at);
  return id;
}

beforeEach(() => documents.clear());

describe("completeErasures", () => {
  it("erases an item still empty once its time is over", async () => {
    const root = new Y.Doc();
    const id = deleted(root, 1_000);
    await completeErasures(root, 999);
    expect(pagesOf(root).has(id)).toBe(true);
    await completeErasures(root, 1_000);
    expect(pagesOf(root).has(id)).toBe(false);
  });

  it("keeps in the trash an item written in the meantime", async () => {
    const root = new Y.Doc();
    const id = deleted(root, 1_000);
    documents.set(id, { synced: true, denied: null, doc: written() });
    await completeErasures(root, 2_000);
    expect(pagesOf(root).has(id)).toBe(true);
    expect(erasureOf(root, id)).toBeNull();
    expect(pendingErasures(root)).toEqual([]);
  });

  it("keeps the mark of an item that cannot be read yet", async () => {
    const root = new Y.Doc();
    const offline = deleted(root, 1_000);
    const unsynced = deleted(root, 1_000);
    documents.set(offline, new Error("sync stopped"));
    documents.set(unsynced, { synced: false, denied: null, doc: new Y.Doc() });
    await completeErasures(root, 2_000);
    expect(pagesOf(root).has(offline)).toBe(true);
    expect(pagesOf(root).has(unsynced)).toBe(true);
    expect(
      pendingErasures(root)
        .map((p) => p.id)
        .sort(),
    ).toEqual([offline, unsynced].sort());
    // Back online: erased.
    documents.clear();
    await completeErasures(root, 3_000);
    expect(pendingErasures(root)).toEqual([]);
    expect(pagesOf(root).has(offline)).toBe(false);
  });

  it("never erases an item restored, or given a title", async () => {
    const root = new Y.Doc();
    const restored = deleted(root, 1_000);
    restorePage(root, restored);
    const titled = deleted(root, 1_000);
    root.transact(() => {
      const title = (pagesOf(root).get(titled) as Y.Map<unknown>).get("title") as Y.Text;
      title.insert(0, "Plans");
    });
    await completeErasures(root, 2_000);
    expect(pagesOf(root).has(restored)).toBe(true);
    expect(pagesOf(root).has(titled)).toBe(true);
    expect(erasureOf(root, titled)).toBeNull();
  });
});
