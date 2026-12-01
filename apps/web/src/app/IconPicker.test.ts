import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { fold, matches, rank } from "./icon-search.ts";

const data = JSON.parse(readFileSync(new URL("./emoji/fr.json", import.meta.url), "utf8")) as {
  groups: { id: number }[];
  emojis: [string, string, string, number, string[]?][];
};

describe("icon picker", () => {
  it("searches without case or accents, every word", () => {
    expect(fold("Café Crème")).toBe("cafe creme");
    expect(matches(fold("visage souriant|joie"), "Souri JOIE")).toBe(true);
    expect(matches(fold("visage souriant"), "souriant chat")).toBe(false);
  });

  it("ranks the name before the keywords", () => {
    expect(rank("fusee", "Fusée")).toBe(0);
    expect(rank("fusee spatiale", "fusée")).toBe(1);
    expect(rank("grande fusee", "fusée")).toBe(2);
    expect(rank("astronaute", "fusée")).toBe(4);
  });

  it("ships emojis that fit the icon value (32 characters)", () => {
    expect(data.emojis.length).toBeGreaterThan(1500);
    const groups = new Set(data.groups.map((g) => g.id));
    for (const [emoji, label, , group, skins] of data.emojis) {
      expect(label).not.toBe("");
      expect(groups.has(group)).toBe(true);
      for (const value of [emoji, ...(skins ?? [])]) expect(value.length).toBeLessThanOrEqual(32);
      if (skins) expect(skins).toHaveLength(5);
    }
  });
});
