import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { readTree } from "./tree.ts";
import {
  type BoardElement,
  createWhiteboard,
  elementsOf,
  mergeRemote,
  type RemoteChange,
  readElements,
  type SceneElement,
  WHITEBOARD_KIND,
  WhiteboardSync,
  whiteboardFileIds,
  whiteboardTexts,
  writeElements,
} from "./whiteboard.ts";

function rect(id: string, index: string, extra: Record<string, unknown> = {}): SceneElement {
  return {
    id,
    type: "rectangle",
    index,
    x: 0,
    y: 0,
    width: 100,
    height: 50,
    version: 1,
    isDeleted: false,
    ...extra,
  };
}

function sync(a: Y.Doc, b: Y.Doc): void {
  Y.applyUpdate(a, Y.encodeStateAsUpdate(b));
  Y.applyUpdate(b, Y.encodeStateAsUpdate(a));
}

describe("whiteboards (ADR 0029)", () => {
  it("are items of the tree", () => {
    const root = new Y.Doc();
    const id = createWhiteboard(root, { title: "Plan" });
    expect(readTree(root).get(id)?.kind).toBe(WHITEBOARD_KIND);
  });

  it("store one map per element, in stacking order", () => {
    const doc = new Y.Doc();
    writeElements(doc, [rect("b", "a1"), rect("a", "a0", { points: [[0, 0]] })]);
    expect(elementsOf(doc).get("a")).toBeInstanceOf(Y.Map);
    expect(readElements(doc).map((e) => e.id)).toEqual(["a", "b"]);
    expect(readElements(doc)[0]?.points).toEqual([[0, 0]]);
    expect("isDeleted" in (readElements(doc)[0] ?? {})).toBe(false);
  });

  it("merge two devices changing different elements and different fields", () => {
    const a = new Y.Doc();
    const b = new Y.Doc();
    writeElements(a, [rect("r", "a0"), rect("s", "a1")]);
    sync(a, b);
    // Offline on both sides: one moves r, the other colors r and deletes s.
    writeElements(a, [rect("r", "a0", { x: 40, version: 2 })]);
    writeElements(b, [
      rect("r", "a0", { strokeColor: "#e03131", version: 2 }),
      rect("s", "a1", { isDeleted: true }),
      rect("t", "a2"),
    ]);
    sync(a, b);
    for (const doc of [a, b]) {
      const elements = readElements(doc);
      expect(elements.map((e) => e.id)).toEqual(["r", "t"]);
      expect(elements[0]?.x).toBe(40);
      expect(elements[0]?.strokeColor).toBe("#e03131");
    }
  });

  it("write only the elements whose version moved, and do not echo them", () => {
    const doc = new Y.Doc();
    const binding = new WhiteboardSync(doc);
    expect(binding.initial()).toEqual([]);
    const seen: RemoteChange[] = [];
    const off = binding.observe((change) => seen.push(change));
    let updates = 0;
    doc.on("update", () => updates++);
    expect(binding.push([rect("r", "a0")])).toBe(true);
    expect(binding.push([rect("r", "a0")])).toBe(false);
    expect(binding.push([rect("r", "a0", { x: 5, version: 2 })])).toBe(true);
    expect(updates).toBe(2);
    expect(seen).toEqual([]);
    // Deleted in the scene: removed from the document, once.
    expect(binding.push([rect("r", "a0", { version: 3, isDeleted: true })])).toBe(true);
    expect(binding.push([rect("r", "a0", { version: 3, isDeleted: true })])).toBe(false);
    expect(readElements(doc)).toEqual([]);
    off();
  });

  it("report the changes of another device", () => {
    const local = new Y.Doc();
    const remote = new Y.Doc();
    writeElements(remote, [rect("r", "a0"), rect("s", "a1")]);
    sync(local, remote);
    const binding = new WhiteboardSync(local);
    expect(binding.initial().map((e) => e.id)).toEqual(["r", "s"]);
    const seen: RemoteChange[] = [];
    binding.observe((change) => seen.push(change));
    writeElements(remote, [
      rect("r", "a0", { x: 9, version: 2 }),
      rect("s", "a1", { isDeleted: true }),
    ]);
    sync(local, remote);
    expect(seen).toHaveLength(1);
    expect(seen[0]?.changed.map((e) => [e.id, e.x])).toEqual([["r", 9]]);
    expect(seen[0]?.removed).toEqual(["s"]);
    // Already known: pushing the scene back writes nothing.
    expect(binding.push([rect("r", "a0", { x: 9, version: 2 })])).toBe(false);
  });

  it("merge a remote change into a scene", () => {
    const scene = [rect("a", "a0"), rect("b", "a1"), rect("c", "a2")];
    const change: RemoteChange = {
      changed: [
        { id: "d", index: "a0V" },
        { id: "c", index: "a3", x: 1 },
      ] as BoardElement[],
      removed: ["b"],
    };
    const merged = mergeRemote(scene, change, (els) => els as unknown as SceneElement[]);
    expect(merged.map((e) => e.id)).toEqual(["a", "d", "c"]);
  });

  it("list the files shown by images", () => {
    const doc = new Y.Doc();
    writeElements(doc, [
      rect("i", "a0", { type: "image", fileId: "f1" }),
      rect("r", "a1", { fileId: "ignored" }),
    ]);
    expect([...whiteboardFileIds(doc)]).toEqual(["f1"]);
  });

  it("list their texts in stacking order", () => {
    const doc = new Y.Doc();
    writeElements(doc, [
      rect("t", "a2", { type: "text", text: "wrapped\nline", originalText: "wrapped line" }),
      rect("f", "a0", { type: "frame", name: "Sprint" }),
      rect("r", "a1"),
    ]);
    expect(whiteboardTexts(doc)).toEqual(["Sprint", "wrapped line"]);
  });
});
