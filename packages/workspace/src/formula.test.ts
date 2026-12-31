import { describe, expect, it } from "vitest";
import { renameInFormula } from "./formula.ts";
import cases from "./formula-cases.json" with { type: "json" };
import { type PropertyRecord, PropertySnapshot } from "./properties.ts";

interface CaseProperty {
  name: string;
  type: string;
  value?: unknown;
  formula?: string;
  options?: { id: string; name: string }[];
}

function record(id: string, p: CaseProperty): PropertyRecord {
  return {
    id,
    name: p.name,
    type: p.type,
    display: "filled",
    order: id,
    createdAt: 0,
    options: (p.options ?? []).map((o, i) => ({ ...o, color: "gray", order: String(i) })),
    numberFormat: "plain",
    required: false,
    single: false,
    relationTo: null,
    relationFilters: [],
    reverseOf: null,
    rollup: null,
    formula: p.formula ?? "",
    formulaType: null,
  };
}

const props = cases.properties as CaseProperty[];
const people = cases.people as Record<string, string>;
const page = { title: cases.title, createdAt: 1, createdBy: null, editedAt: null, editedBy: null };
const options = { today: cases.today, now: cases.now, names: (id: string) => people[id] ?? id };

function run(formula: string) {
  const records = [
    ...props.map((p, i) => record(`p${String(i).padStart(2, "0")}`, p)),
    record("zz", { name: "Case", type: "formula", formula }),
  ];
  const snapshot = new PropertySnapshot(records);
  const raw = Object.fromEntries(records.map((r, i) => [r.id, props[i]?.value ?? null]));
  const values = snapshot.values(raw, page, options);
  return {
    result: snapshot.formulas(values, page, options).get("zz"),
    type: snapshot.get("zz")?.formulaType,
  };
}

describe("formulas: shared cases (#94)", () => {
  for (const c of cases.cases as {
    formula: string;
    value?: unknown;
    error?: string;
    type?: string;
  }[]) {
    it(c.formula, () => {
      const { result, type } = run(c.formula);
      if (c.error) expect(result && "error" in result && result.error.code).toBe(c.error);
      else expect(result && "value" in result ? result.value : result).toEqual(c.value);
      if (c.type) expect(type).toBe(c.type);
    });
  }
});

describe("formulas: renaming", () => {
  it("follows a renamed property, and only it", () => {
    expect(
      renameInFormula('prop("Price") * prop("price ") + prop("Qty")', "price", 'Unit "€"'),
    ).toBe('prop("Unit \\"€\\"") * prop("price ") + prop("Qty")');
    expect(renameInFormula('"prop(\\"Price\\")"', "Price", "X")).toBe('"prop(\\"Price\\")"');
  });
});
