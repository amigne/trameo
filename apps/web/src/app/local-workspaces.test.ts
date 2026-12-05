import { describe, expect, it } from "vitest";
import { lostWorkspaces } from "./local-workspaces.ts";

const a = { id: "a", root_doc_id: "space-a" };
const b = { id: "b", root_doc_id: "space-b" };

describe("lostWorkspaces", () => {
  it("lists the workspaces the server no longer returns", () => {
    expect(lostWorkspaces([a, b], [a])).toEqual(["space-b"]);
    expect(lostWorkspaces([a], [a, b])).toEqual([]);
  });

  it("finds nothing on a device that knew no list yet", () => {
    expect(lostWorkspaces(null, [a])).toEqual([]);
  });
});
