import { describe, expect, it } from "vitest";
import type { PropertyRecord, PropertyValue } from "./properties.ts";
import {
  dayText,
  renameColumnText,
  renderRowTemplate,
  rowVariables,
  type TemplateNode,
  templateValueText,
} from "./row-template.ts";
import cases from "./row-template-cases.json" with { type: "json" };

const names = {
  person: (id: string) => (cases.names.people as Record<string, string>)[id] ?? "Former member",
  page: (id: string) => (cases.names.pages as Record<string, string>)[id] ?? null,
};

describe("rendering a template of rows (#347), cases shared with the server", () => {
  for (const item of cases.render) {
    it(item.name, () => {
      const rendered = renderRowTemplate(item.template as TemplateNode | null, {
        ...item.row,
        values: new Map(Object.entries(item.row.values)),
      });
      expect(rendered.content).toEqual(item.content);
      expect(rendered.unknown).toEqual(item.unknown);
    });
  }

  it("does not change the template", () => {
    const template = cases.render[0]?.template as TemplateNode;
    const before = structuredClone(template);
    renderRowTemplate(template, { name: "x", date: "", author: "", values: new Map() });
    expect(template).toEqual(before);
  });
});

describe("text of the values", () => {
  for (const item of cases.values) {
    it(`${item.type}: ${JSON.stringify(item.value)}`, () => {
      const property = { type: item.type, options: item.options } as Pick<
        PropertyRecord,
        "type" | "options"
      >;
      expect(templateValueText(property, (item.value ?? undefined) as PropertyValue, names)).toBe(
        item.text,
      );
    });
  }

  for (const item of cases.days) {
    it(`day of ${item.ms}`, () => expect(dayText(item.ms)).toBe(item.text));
  }

  it("gives the variables of a row, by column name", () => {
    const columns = [
      { id: "c1", name: "IP Address", type: "text", options: [] },
      { id: "c2", name: "Owner", type: "person", options: [] },
    ] as unknown as PropertyRecord[];
    const values = new Map<string, PropertyValue>([
      ["c1", "10.0.0.1"],
      ["c2", ["u2"]],
    ]);
    const row = rowVariables(
      { title: " LAB01 ", createdAt: 1797155280000, createdBy: "u1" },
      columns,
      values,
      names,
    );
    expect(row).toEqual({
      name: "LAB01",
      date: "2026-12-13",
      author: "Ana Silva",
      values: new Map([
        ["ip address", "10.0.0.1"],
        ["owner", "Bruno"],
      ]),
    });
  });
});

describe("renaming a column in a template", () => {
  it("renames its variables only", () => {
    expect(
      renameColumnText("{{prop: ip address}} {{prop:Gateway}} {{Name}}", "IP Address", "IP"),
    ).toBe("{{prop:IP}} {{prop:Gateway}} {{Name}}");
    expect(renameColumnText("{{prop:Gateway}}", "IP Address", "IP")).toBeNull();
  });

  it("reads a long text at once", () => {
    const started = performance.now();
    expect(renameColumnText(`{{prop:${" ".repeat(200_000)}x`, "IP Address", "IP")).toBeNull();
    expect(performance.now() - started).toBeLessThan(5_000);
  });
});

describe("the size of the content", () => {
  it("leaves the variables as written once the values add too much", () => {
    const template = {
      type: "doc",
      content: [
        { type: "paragraph", content: [{ type: "text", text: "{{name}}".repeat(100_000) }] },
      ],
    };
    const row = { name: "n".repeat(20_000), date: "", author: "", values: new Map() };
    const text = renderRowTemplate(template, row).content[0]?.content?.[0]?.text ?? "";
    expect(text.startsWith(row.name)).toBe(true);
    expect(text.length).toBeLessThanOrEqual(1_800_000);
  });
});
