import { afterEach, describe, expect, it, vi } from "vitest";
import { newUuid } from "./uuid.ts";

const V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

describe("newUuid", () => {
  afterEach(() => vi.restoreAllMocks());

  it("returns a v4 UUID in a secure context", () => {
    expect(newUuid()).toMatch(V4);
  });

  it("returns distinct v4 UUIDs without crypto.randomUUID (plain HTTP)", () => {
    vi.spyOn(crypto, "randomUUID", "get").mockReturnValue(
      undefined as unknown as typeof crypto.randomUUID,
    );
    const a = newUuid();
    const b = newUuid();
    expect(a).toMatch(V4);
    expect(b).toMatch(V4);
    expect(a).not.toBe(b);
  });
});
