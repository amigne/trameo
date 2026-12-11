import { describe, expect, it } from "vitest";
import { presenceColor, presenceUser } from "./presence.ts";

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
});
