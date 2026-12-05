import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createSynced, isSynced, syncedOf } from "./synced.ts";
import { readTree } from "./tree.ts";

describe("synced contents (ADR 0028)", () => {
  it("are registered in the root document, outside the tree", () => {
    const root = new Y.Doc();
    const id = createSynced(root, "account");
    expect(isSynced(root, id)).toBe(true);
    expect(isSynced(root, "other")).toBe(false);
    expect(syncedOf(root).get(id)?.get("createdBy")).toBe("account");
    expect(readTree(root).get(id)).toBeUndefined();
  });

  it("survive a merge between two devices", () => {
    const a = new Y.Doc();
    const b = new Y.Doc();
    const first = createSynced(a);
    const second = createSynced(b);
    Y.applyUpdate(a, Y.encodeStateAsUpdate(b));
    Y.applyUpdate(b, Y.encodeStateAsUpdate(a));
    for (const doc of [a, b]) {
      expect(isSynced(doc, first) && isSynced(doc, second)).toBe(true);
    }
  });
});
