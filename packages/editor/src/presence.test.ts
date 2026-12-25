import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { presenceColor, presenceUser, showableCursor } from "./presence.ts";

describe("presence", () => {
  it("gives each account the same colour everywhere", () => {
    const id = "0b6f1c1e-2f63-4c55-9d2a-3f0b8f1d6c11";
    expect(presenceColor(id)).toBe(presenceColor(id));
    expect(presenceColor(id)).toMatch(/^#[0-9a-f]{6}$/);
  });

  it("reads the account the server stamped, and nothing else", () => {
    expect(presenceUser({ user: { id: "u1" }, cursor: null })).toBe("u1");
    expect(presenceUser({ user: { name: "Bob" } })).toBeNull();
    expect(presenceUser({})).toBeNull();
    expect(presenceUser(null)).toBeNull();
  });

  it("leaves out a selection that cannot be placed in the document", () => {
    const doc = new Y.Doc();
    const content = doc.getXmlFragment("content");
    content.insert(0, [new Y.XmlText("abc")]);
    const at = Y.relativePositionToJSON(Y.createRelativePositionFromTypeIndex(content, 0));
    expect(showableCursor({ user: {} }, doc)).toBe(true);
    expect(showableCursor({ cursor: null }, doc)).toBe(true);
    expect(showableCursor({ cursor: { anchor: at, head: at } }, doc)).toBe(true);
    for (const cursor of [{}, 5, { anchor: at }, { anchor: {}, head: {} }, { anchor: 1, head: 2 }])
      expect(showableCursor({ cursor }, doc)).toBe(false);
  });
});
