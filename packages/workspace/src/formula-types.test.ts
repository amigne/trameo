import { describe, expect, it } from "vitest";
import { type FormulaType, formulaType, parseFormula } from "./formula.ts";
import { cleanPropertyName, type PropertyRecord, PropertySnapshot } from "./properties.ts";

function record(id: string, name: string, type: string, formula = ""): PropertyRecord {
  return {
    id,
    name,
    type,
    display: "filled",
    order: id,
    createdAt: 0,
    options: [],
    numberFormat: "plain",
    required: false,
    single: false,
    relationTo: null,
    reverseOf: null,
    rollup: null,
    formula,
    formulaType: null,
  };
}

const BASES = [record("n", "N", "number"), record("t", "T", "text"), record("d", "D", "date")];

/** The typing before #455, kept as the reference: no cache at all. */
function uncached(props: PropertyRecord[]): Map<string, FormulaType> {
  const byName = new Map(props.map((p) => [p.name.toLowerCase(), p]));
  const typing = new Set<string>();
  const typeOf = (p: PropertyRecord): FormulaType => {
    let tree: ReturnType<typeof parseFormula>;
    try {
      tree = parseFormula(p.formula);
    } catch {
      return "any";
    }
    if (typing.has(p.id)) return "any";
    typing.add(p.id);
    try {
      return formulaType(tree, (name) => {
        const target = byName.get(cleanPropertyName(name).toLowerCase());
        if (!target) return "any";
        if (target.type === "formula") return typeOf(target);
        return target.type === "number" ? "number" : target.type === "date" ? "date" : "text";
      });
    } finally {
      typing.delete(p.id);
    }
  };
  return new Map(props.filter((p) => p.type === "formula").map((p) => [p.id, typeOf(p)]));
}

/** Deterministic pseudo-random numbers (mulberry32). */
function random(seed: number): () => number {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

describe("formula types (#455)", () => {
  it("are those of the uncached typing, cycles included", () => {
    const next = random(455);
    const pick = <T>(items: readonly T[]): T => items[Math.floor(next() * items.length)] as T;
    for (let round = 0; round < 300; round++) {
      const count = 1 + Math.floor(next() * 8);
      const names = [
        ...BASES.map((p) => p.name),
        ...Array.from({ length: count }, (_, i) => `F${i}`),
      ];
      const term = () => `prop("${pick(names)}")`;
      const forms = [
        term,
        () => `${term()} + ${term()}`,
        () => `if(true, ${term()}, ${term()})`,
        () => `${term()} + 1`,
        () => `"x" + ${term()}`,
      ];
      const formulas = Array.from({ length: count }, (_, i) =>
        record(`f${i}`, `F${i}`, "formula", pick(forms)()),
      );
      const props = [...BASES, ...formulas].sort(() => next() - 0.5);
      const snapshot = new PropertySnapshot(props);
      const expected = uncached(props);
      for (const [id, type] of expected) expect(snapshot.get(id)?.formulaType).toBe(type);
    }
  });

  it("are found at once for formulas reading the previous ones", () => {
    const props = [...BASES, record("f0", "F0", "formula", 'prop("N")')];
    for (let k = 1; k < 200; k++) {
      const read = Array.from({ length: Math.min(k, 20) }, (_, i) => `prop("F${k - 1 - i}")`);
      props.push(record(`f${k}`, `F${k}`, "formula", read.join(" + ")));
    }
    const start = performance.now();
    const snapshot = new PropertySnapshot(props);
    // Parsing included; without the cache, this would not end (each formula doubles it).
    expect(performance.now() - start).toBeLessThan(500);
    expect(snapshot.get("f199")?.formulaType).toBe("number");
  });
});
