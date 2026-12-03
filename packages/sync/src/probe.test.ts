import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { withGeneration } from "./client.ts";
import { hasNoNewItems } from "./probe.ts";

describe("restore generation (ADR 0019)", () => {
  it("adds the generation to the sync address", () => {
    expect(withGeneration("wss://n.ex/sync", "abc")).toBe("wss://n.ex/sync?generation=abc");
    expect(withGeneration("wss://n.ex/sync?x=1", "a b")).toBe(
      "wss://n.ex/sync?x=1&generation=a%20b",
    );
    expect(withGeneration("wss://n.ex/sync", null)).toBe("wss://n.ex/sync");
  });

  it("tells what the server lacks from its state vector", () => {
    const server = new Y.Doc();
    server.getText("t").insert(0, "avant");
    const local = new Y.Doc();
    Y.applyUpdate(local, Y.encodeStateAsUpdate(server));
    expect(hasNoNewItems(Y.encodeStateAsUpdate(local, Y.encodeStateVector(server)))).toBe(true);

    // Written after the backup: the restored server lacks it.
    local.getText("t").insert(5, " après");
    expect(hasNoNewItems(Y.encodeStateAsUpdate(local, Y.encodeStateVector(server)))).toBe(false);

    // Deletions are always written whole, known or not: they are not counted.
    server.getText("t").delete(0, 1);
    const known = new Y.Doc();
    Y.applyUpdate(known, Y.encodeStateAsUpdate(server));
    expect(hasNoNewItems(Y.encodeStateAsUpdate(known, Y.encodeStateVector(server)))).toBe(true);
  });
});
