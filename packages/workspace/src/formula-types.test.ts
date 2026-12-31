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
    relationFilters: [],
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
  it("are those of the uncached typing", () => {
    const next = random(455);
    const pick = <T>(items: readonly T[]): T => items[Math.floor(next() * items.length)] as T;
    for (let round = 0; round < 300; round++) {
      const count = 1 + Math.floor(next() * 8);
      // Each formula reads only some of those before it.
      const names = BASES.map((p) => p.name);
      const term = () => `prop("${pick(names)}")`;
      const forms = [
        term,
        () => `${term()} + ${term()}`,
        () => `if(true, ${term()}, ${term()})`,
        () => `${term()} + 1`,
        () => `"x" + ${term()}`,
      ];
      const formulas = Array.from({ length: count }, (_, i) => {
        const formula = record(`f${i}`, `F${i}`, "formula", pick(forms)());
        names.push(formula.name);
        return formula;
      });
      const props = [...BASES, ...formulas].sort(() => next() - 0.5);
      const snapshot = new PropertySnapshot(props);
      const expected = uncached(props);
      for (const [id, type] of expected) expect(snapshot.get(id)?.formulaType).toBe(type);
    }
  });

  it("are found at once for formulas all reading each other", () => {
    const count = 60;
    const formulas = Array.from({ length: count }, (_, k) => {
      const read = Array.from({ length: count }, (_, i) => `prop("F${i}")`);
      return record(`f${k}`, `F${k}`, "formula", read.filter((_, i) => i !== k).join(" + "));
    });
    const start = performance.now();
    const snapshot = new PropertySnapshot([
      ...formulas,
      record("text", "Text", "formula", '"x" + prop("F0")'),
    ]);
    const results = snapshot.formulas(new Map());
    expect(performance.now() - start).toBeLessThan(1000);
    expect(snapshot.get("f0")?.formulaType).toBe("any");
    expect(snapshot.get("text")?.formulaType).toBe("text");
    const first = results.get("f0");
    expect(first && "error" in first && first.error.code).toBe("cycle");
  });

  it("give a type and a value to a long chain", () => {
    const chain = Array.from({ length: 399 }, (_, k) =>
      record(`f${k}`, `F${k}`, "formula", `prop("F${k + 1}") + 1`),
    );
    const snapshot = new PropertySnapshot([...chain, record("f399", "F399", "formula", "1")]);
    expect(snapshot.get("f0")?.formulaType).toBe("number");
    expect(snapshot.formulas(new Map()).get("f0")).toEqual({ value: 400 });
  });

  it("share a limit of text between the formulas of a page", () => {
    const seven = (name: string) => `concat(${Array(7).fill(`prop("${name}")`).join(", ")})`;
    const many = Array.from({ length: 97 }, (_, k) =>
      record(`f${k + 3}`, `F${k + 3}`, "formula", Array(5).fill('length(prop("F2"))').join("+")),
    );
    const results = new PropertySnapshot([
      record("f0", "F0", "formula", `concat("${"x".repeat(1900)}")`),
      record("f1", "F1", "formula", seven("F0")),
      record("f2", "F2", "formula", seven("F1")),
      ...many,
    ]).formulas(new Map());
    const last = results.get("f99");
    expect(results.get("f10")).toEqual({ value: 5 * 1900 * 49 });
    expect(last && "error" in last && last.error.code).toBe("length");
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
