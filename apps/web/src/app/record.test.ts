import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { hasContent } from "./record.ts";

describe("record preview", () => {
  it("shows a page only when it has content", () => {
    const doc = new Y.Doc();
    const fragment = doc.getXmlFragment("content");
    expect(hasContent(fragment)).toBe(false);
    fragment.insert(0, [new Y.XmlElement("paragraph")]);
    expect(hasContent(fragment)).toBe(false);
    const text = new Y.XmlElement("paragraph");
    text.insert(0, [new Y.XmlText("Hello")]);
    fragment.insert(1, [text]);
    expect(hasContent(fragment)).toBe(true);
    fragment.delete(0, 2);
    fragment.insert(0, [new Y.XmlElement("horizontalRule")]);
    expect(hasContent(fragment)).toBe(true);
  });
});
