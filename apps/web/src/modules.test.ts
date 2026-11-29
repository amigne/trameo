/**
 * Les modules installés convertissent les cas partagés de `fixtures/blocks` exactement
 * comme le serveur (`server/tests/test_blocks.py` lit les mêmes fichiers).
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import type { BlockNode } from "@trameo/editor";
import { describe, expect, it } from "vitest";
import { modules, registry } from "./modules.ts";

interface Fixture {
  description: string;
  modules?: string[];
  doc: BlockNode;
  markdown: string;
  text: string;
}

const dir = join(import.meta.dirname, "../../../fixtures/blocks");
const fixtures = readdirSync(dir)
  .filter((name) => name.endsWith(".json"))
  .sort()
  .map((name) => [name, JSON.parse(readFileSync(join(dir, name), "utf8")) as Fixture] as const);
const installed = new Set(modules.map((m) => m.id));

describe("cas partagés client/serveur", () => {
  it("trouve les cas", () => expect(fixtures.length).toBeGreaterThan(5));

  for (const [name, fixture] of fixtures) {
    const missing = (fixture.modules ?? []).filter((id) => !installed.has(id));
    it.skipIf(missing.length > 0)(`${name} : ${fixture.description}`, () => {
      expect(registry.toMarkdown(fixture.doc)).toBe(fixture.markdown);
      expect(registry.plainText(fixture.doc)).toBe(fixture.text);
    });
  }
});

describe("registre", () => {
  it("refuse deux modules qui déclarent le même bloc", async () => {
    const { BlockRegistry } = await import("@trameo/editor");
    const [core] = modules;
    if (!core) throw new Error("module de base absent");
    const clone = { ...core, id: "copie" };
    expect(() => new BlockRegistry([core, clone])).toThrow(/déjà déclaré par « core »/);
  });

  it("propose les blocs de tous les modules dans le menu « / »", () => {
    const ids = registry.slashItems.map((item) => item.id);
    expect(ids).toContain("heading-1");
    expect(ids).toContain("callout");
    expect(ids).toContain("progress-bar");
  });
});
