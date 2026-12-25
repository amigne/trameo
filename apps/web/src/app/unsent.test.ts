// @vitest-environment happy-dom
import { beforeEach, describe, expect, it } from "vitest";
import {
  hasEnded,
  hasUnsent,
  keysOfEndedSession,
  markEnded,
  setUnsent,
  unsentDocuments,
} from "./unsent.ts";

beforeEach(() => localStorage.clear());

describe("changes kept after the end of a session (#860)", () => {
  it("lists the documents to send, by account", async () => {
    setUnsent("ada", "page-a", true);
    setUnsent("ada", "page-b", true);
    setUnsent("ada", "page-a", false);
    expect(unsentDocuments("ada")).toEqual(["page-b"]);
    expect(await hasUnsent("ada")).toBe(true);
    expect(await hasUnsent("bob")).toBe(false);
    setUnsent("ada", "page-b", false);
    expect(await hasUnsent("ada")).toBe(false);
    expect(localStorage.length).toBe(0);
  });

  it("survives an unreadable list", () => {
    localStorage.setItem("trameo.unsent.ada", "{");
    expect(unsentDocuments("ada")).toEqual([]);
  });

  it("remembers that the session ended", () => {
    markEnded(true);
    expect(hasEnded()).toBe(true);
    markEnded(false);
    expect(hasEnded()).toBe(false);
  });

  it("keeps the keys of the account whose changes wait, and the theme", () => {
    const keys = [
      "trameo.theme",
      "trameo.user",
      "trameo.session-ended",
      "trameo.unsent.ada",
      "trameo.generation.ada",
      "trameo.generation.bob",
      "trameo.formats",
      "other",
    ];
    expect(keysOfEndedSession(keys, "ada", "trameo.user")).toEqual([
      "trameo.generation.bob",
      "trameo.formats",
    ]);
  });
});
