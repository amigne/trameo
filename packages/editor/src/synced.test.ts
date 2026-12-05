import { describe, expect, it } from "vitest";
import { collectSyncedIds } from "./synced.ts";

describe("collectSyncedIds (ADR 0028)", () => {
  it("lists the synced blocks of a page once, without looking inside them", () => {
    const doc = {
      type: "doc",
      content: [
        { type: "syncedBlock", attrs: { syncId: "a" } },
        {
          type: "columns",
          content: [{ type: "column", content: [{ type: "syncedBlock", attrs: { syncId: "b" } }] }],
        },
        {
          type: "syncedBlock",
          attrs: { syncId: "a" },
          content: [{ type: "syncedBlock", attrs: { syncId: "c" } }],
        },
        { type: "syncedBlock", attrs: { syncId: null } },
      ],
    };
    expect(collectSyncedIds(doc)).toEqual(["a", "b"]);
  });
});
