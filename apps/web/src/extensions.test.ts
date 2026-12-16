import { describe, expect, it } from "vitest";
import { type ClientModules, modulesFingerprint } from "./extensions.ts";

const module = (id: string, extra: Partial<ClientModules["modules"][number]> = {}) => ({
  id,
  version: "1.0.0",
  sha256: `sha-${id}`,
  url: `/api/v1/modules/files/${id}/x/index.js`,
  styles: [],
  workspace_ids: [],
  ...extra,
});
const list = (...modules: ClientModules["modules"]): ClientModules => ({
  safe_mode: false,
  modules,
});

describe("modules fingerprint (#355)", () => {
  it("ignores the order of modules and of their workspaces", () => {
    expect(
      modulesFingerprint(list(module("a", { workspace_ids: ["w1", "w2"] }), module("b"))),
    ).toBe(modulesFingerprint(list(module("b"), module("a", { workspace_ids: ["w2", "w1"] }))));
  });

  it("no list is the same as an empty one", () => {
    expect(modulesFingerprint(null)).toBe(modulesFingerprint(list()));
  });

  it("changes with a module added or removed", () => {
    expect(modulesFingerprint(list(module("a")))).not.toBe(modulesFingerprint(list()));
    expect(modulesFingerprint(list(module("a")))).not.toBe(
      modulesFingerprint(list(module("a"), module("b"))),
    );
  });

  it("changes with a version, a checksum or the workspaces", () => {
    const base = modulesFingerprint(list(module("a")));
    expect(modulesFingerprint(list(module("a", { version: "1.0.1" })))).not.toBe(base);
    expect(modulesFingerprint(list(module("a", { sha256: "other" })))).not.toBe(base);
    expect(modulesFingerprint(list(module("a", { workspace_ids: ["w1"] })))).not.toBe(base);
  });

  it("changes with safe mode", () => {
    expect(modulesFingerprint({ safe_mode: true, modules: [] })).not.toBe(
      modulesFingerprint(list()),
    );
  });
});
