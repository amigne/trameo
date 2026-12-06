import { describe, expect, it } from "vitest";
import { sameDocumentAnchor } from "./links.ts";

describe("sameDocumentAnchor", () => {
  it("reads the anchor of a link to a heading of the page", () => {
    expect(sameDocumentAnchor("#introduction")).toBe("introduction");
    expect(sameDocumentAnchor("#mise-en-œuvre")).toBe("mise-en-œuvre");
    expect(sameDocumentAnchor("#mise-en-%C5%93uvre")).toBe("mise-en-œuvre");
  });

  it("keeps an anchor that is not valid percent-encoding", () => {
    expect(sameDocumentAnchor("#100%")).toBe("100%");
  });

  it("ignores other addresses", () => {
    expect(sameDocumentAnchor("#")).toBeNull();
    expect(sameDocumentAnchor("https://example.com/#intro")).toBeNull();
    expect(sameDocumentAnchor("/p/abc#intro")).toBeNull();
    expect(sameDocumentAnchor("mailto:someone@example.com")).toBeNull();
  });
});
