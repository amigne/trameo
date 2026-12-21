import { describe, expect, it } from "vitest";
import en from "./emoji/en.json" with { type: "json" };
import fr from "./emoji/fr.json" with { type: "json" };
import { fold } from "./icon-search.ts";

type Row = [string, string, string, number, string[]?];

/** What the picker searches: the name and keywords, folded. */
function found(rows: Row[], query: string): string[] {
  return rows
    .filter(([, label, keywords]) => fold(`${label}|${keywords}`).includes(fold(query)))
    .map(([emoji]) => emoji);
}

describe("emoji names in the interface language (#555)", () => {
  const english = en.emojis as Row[];
  const french = fr.emojis as Row[];

  it("has the same emojis and groups in every language", () => {
    expect(english.map(([emoji]) => emoji)).toEqual(french.map(([emoji]) => emoji));
    expect(en.groups.map((g) => g.id)).toEqual(fr.groups.map((g) => g.id));
  });

  it("finds and names emojis in English and in French", () => {
    expect(found(english, "dog")).toContain("🐶");
    expect(found(french, "chien")).toContain("🐶");
    expect(found(english, "chien")).not.toContain("🐶");
    expect(english.find(([emoji]) => emoji === "🐶")?.[1]).toBe("dog face");
    expect(en.groups.find((g) => g.key === "animals-nature")?.label).toMatch(/animals/i);
    expect(fr.groups.find((g) => g.key === "animals-nature")?.label).toMatch(/animaux/i);
  });
});
