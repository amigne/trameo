import { describe, expect, it, vi } from "vitest";

vi.mock("./native.ts", () => ({ native: { platform: "windows", version: "0.2.0" } }));
vi.mock("./api.ts", () => ({ api: {} }));
vi.mock("./i18n.ts", () => ({ useAppT: () => (text: string) => text }));

const { versionsDiffer } = await import("./version-warning.tsx");

describe("versions of the application and its server (#353)", () => {
  it("warns only when both are known and differ", () => {
    expect(versionsDiffer("0.2.0", "0.1.3")).toBe(true);
    expect(versionsDiffer("0.2.0", "0.2.0")).toBe(false);
    expect(versionsDiffer("0.2.0", " 0.2.0 ")).toBe(false);
    // In a browser, or before the server says: nothing to compare.
    expect(versionsDiffer(null, "0.1.3")).toBe(false);
    expect(versionsDiffer("0.2.0", null)).toBe(false);
    expect(versionsDiffer("0.2.0", undefined)).toBe(false);
  });

  it("reads the npm and Python spellings of a pre-release as one (#557)", () => {
    expect(versionsDiffer("0.3.5-rc.1", "0.3.5rc1")).toBe(false);
    expect(versionsDiffer("0.3.5-beta.2", "0.3.5b2")).toBe(false);
    expect(versionsDiffer("v0.3.5", "0.3.5")).toBe(false);
    // A version in development (#821).
    expect(versionsDiffer("0.4.2-dev", "0.4.2.dev0")).toBe(false);
    expect(versionsDiffer("0.4.2-dev", "0.4.2")).toBe(true);
    expect(versionsDiffer("0.3.5-rc.1", "0.3.5rc2")).toBe(true);
    expect(versionsDiffer("0.3.5-rc.1", "0.3.5")).toBe(true);
    expect(versionsDiffer("0.3.5", "0.3.6")).toBe(true);
  });
});
