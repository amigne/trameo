/**
 * The installed modules convert the shared cases of `fixtures/blocks` exactly like the
 * server (`server/tests/test_blocks.py` reads the same files).
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import type { BlockNode } from "@trameo/editor";
import progressModule from "trameo-block-progress";
import { describe, expect, it } from "vitest";
import { modules, registry, setExtensions } from "./modules.ts";

// The reference extension module, as if installed from the interface (#108).
setExtensions([progressModule]);

interface Fixture {
  description: string;
  modules?: string[];
  doc: BlockNode;
  migrated?: BlockNode;
  markdown: string;
  text: string;
}

const dir = join(import.meta.dirname, "../../../fixtures/blocks");
const fixtures = readdirSync(dir)
  .filter((name) => name.endsWith(".json"))
  .sort()
  .map((name) => [name, JSON.parse(readFileSync(join(dir, name), "utf8")) as Fixture] as const);
const installed = new Set(modules.map((m) => m.id));

describe("shared client/server cases", () => {
  it("finds the cases", () => expect(fixtures.length).toBeGreaterThan(5));

  for (const [name, fixture] of fixtures) {
    const missing = (fixture.modules ?? []).filter((id) => !installed.has(id));
    it.skipIf(missing.length > 0)(`${name} : ${fixture.description}`, () => {
      if (fixture.migrated) expect(registry.migrate(fixture.doc)).toEqual(fixture.migrated);
      expect(registry.toMarkdown(fixture.doc)).toBe(fixture.markdown);
      expect(registry.plainText(fixture.doc)).toBe(fixture.text);
    });
  }
});

describe("registre", () => {
  it("refuses two modules that declare the same block", async () => {
    const { BlockRegistry } = await import("@trameo/editor");
    const [core] = modules;
    if (!core) throw new Error("module de base absent");
    const clone = { ...core, id: "copie" };
    expect(() => new BlockRegistry([core, clone])).toThrow(/already declared by "core"/);
  });

  it('offers the blocks of all modules in the "/" menu', () => {
    const ids = registry.slashItems.map((item) => item.id);
    expect(ids).toContain("heading-1");
    expect(ids).toContain("callout");
    expect(ids).toContain("progress-bar");
  });
});

describe("extension modules (#108)", () => {
  it("leaves out a module that breaks the registry, not the others", async () => {
    const { coreModule } = await import("@trameo/blocks-core");
    const clash = { ...progressModule, id: "clash" };
    const failed = setExtensions([progressModule, clash, { ...coreModule, id: "again" }]);
    expect(failed).toEqual(["clash", "again"]);
    expect(modules.map((m) => m.id)).toEqual(["core", "progress"]);
    setExtensions([progressModule]);
  });

  it("hides the entries of a module limited to other workspaces", async () => {
    const { hiddenModules } = await import("./modules.ts");
    setExtensions([progressModule], new Map([["progress", ["w1"]]]));
    expect([...hiddenModules("w1")]).toEqual([]);
    expect([...hiddenModules("w2")]).toEqual(["progress"]);
    setExtensions([progressModule]);
    expect([...hiddenModules("w2")]).toEqual([]);
  });
});
