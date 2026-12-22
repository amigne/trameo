import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import { createFolder, createPage, setAiAccess } from "./ops.ts";
import { readTree } from "./tree.ts";

describe("AI access (#112)", () => {
  it("applies the most restrictive setting of an item and its parents", () => {
    const doc = new Y.Doc();
    const folder = createFolder(doc, { title: "Clients" });
    const page = createPage(doc, { parent: folder, title: "Contrat" });
    const other = createPage(doc, { title: "Notes" });
    setAiAccess(doc, folder, "local");
    let tree = readTree(doc);
    expect(tree.aiAccess(folder)).toBe("local");
    expect(tree.aiAccess(page)).toBe("local");
    expect(tree.inheritedAiAccess(page)).toBe("local");
    expect(tree.aiAccess(other)).toBe("all");

    // A page can restrict further, never loosen.
    setAiAccess(doc, page, "off");
    setAiAccess(doc, folder, "all");
    tree = readTree(doc);
    expect(tree.aiAccess(page)).toBe("off");
    expect(tree.inheritedAiAccess(page)).toBe("all");
    expect(tree.aiAccess(folder)).toBe("all");
    expect(doc.getMap("pages").get(folder)).toBeInstanceOf(Y.Map);
    expect((doc.getMap("pages").get(folder) as Y.Map<unknown>).has("aiAccess")).toBe(false);
  });
});
