import { describe, expect, it } from "vitest";
import { hasLinkScheme, safeLinkHref, sameDocumentAnchor } from "./links.ts";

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

describe("safeLinkHref", () => {
  const base = "https://trameo.example/p/abc";

  it("keeps web, mail and phone addresses", () => {
    expect(safeLinkHref("https://example.com/a", base)).toBe("https://example.com/a");
    expect(safeLinkHref("http://example.com", base)).toBe("http://example.com/");
    expect(safeLinkHref("mailto:someone@example.com", base)).toBe("mailto:someone@example.com");
    expect(safeLinkHref("tel:+41000000000", base)).toBe("tel:+41000000000");
  });

  it("resolves a relative address against the page", () => {
    expect(safeLinkHref("/p/def", base)).toBe("https://trameo.example/p/def");
  });

  it("rejects other schemes", () => {
    expect(safeLinkHref("javascript:alert(1)", base)).toBeNull();
    expect(safeLinkHref(" JavaScript:alert(1)", base)).toBeNull();
    expect(safeLinkHref("data:text/html,<script>alert(1)</script>", base)).toBeNull();
    expect(safeLinkHref("vbscript:msgbox(1)", base)).toBeNull();
    expect(safeLinkHref("file:///etc/passwd", base)).toBeNull();
  });
});

describe("hasLinkScheme", () => {
  it("accepts web, mail and phone addresses only", () => {
    for (const href of ["https://a.example", "HTTP://a.example", "mailto:a@b.c", "tel:+41"]) {
      expect(hasLinkScheme(href)).toBe(true);
    }
    for (const href of ["javascript:alert(1)", "data:text/html,x", "page.md", "#top", ""]) {
      expect(hasLinkScheme(href)).toBe(false);
    }
  });
});
