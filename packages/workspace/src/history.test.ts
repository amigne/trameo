import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { isRestoredField, restoreEntry } from "./history.ts";
import { pagesOf } from "./schema.ts";

function docWith(values: Record<string, unknown>): Y.Doc {
  const doc = new Y.Doc();
  const entry = new Y.Map<unknown>();
  pagesOf(doc).set("p", entry as never);
  for (const [key, value] of Object.entries(values)) {
    entry.set(key, key === "title" ? new Y.Text(String(value)) : value);
  }
  return doc;
}

describe("restoreEntry", () => {
  it("puts back the title, properties and tags of the version", () => {
    const doc = docWith({
      title: "Carnet de voyage",
      icon: "🧳",
      parent: "f",
      "prop:budget": 1200,
      "tag:new": true,
    });
    const changed = restoreEntry(doc, "p", {
      title: "Carnet",
      icon: null,
      parent: "elsewhere",
      "prop:budget": 900,
      "tag:old": true,
    });
    expect(changed).toBe(true);
    const entry = pagesOf(doc).get("p") as unknown as Y.Map<unknown>;
    expect(String(entry.get("title"))).toBe("Carnet");
    expect(entry.get("icon")).toBeNull();
    // Its place in the tree stays.
    expect(entry.get("parent")).toBe("f");
    expect(entry.get("prop:budget")).toBe(900);
    expect(entry.has("tag:new")).toBe(false);
    expect(entry.get("tag:old")).toBe(true);
  });

  it("changes nothing when the entry is as the version, or gone", () => {
    const doc = docWith({ title: "Carnet", "prop:x": [1, 2] });
    expect(restoreEntry(doc, "p", { title: "Carnet", "prop:x": [1, 2] })).toBe(false);
    expect(restoreEntry(doc, "missing", { title: "Autre" })).toBe(false);
  });

  it("knows which fields come back", () => {
    expect(isRestoredField("title")).toBe(true);
    expect(isRestoredField("prop:abc")).toBe(true);
    expect(isRestoredField("trashedAt")).toBe(false);
    expect(isRestoredField("order")).toBe(false);
  });
});
