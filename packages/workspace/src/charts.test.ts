/** Charts of a database (#103): settings read safely, rows grouped and measured. */
import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  addOption,
  bucketOf,
  chartColumns,
  chartData,
  createProperty,
  createView,
  DEFAULT_CHART,
  type PageRecord,
  type PropertyValue,
  readChart,
  readProperties,
  readViews,
  setViewChart,
} from "./index.ts";

function setup() {
  const db = new Y.Doc();
  const status = createProperty(db, "Status", "select");
  const todo = addOption(db, status, "To do");
  const done = addOption(db, status, "Done");
  const amount = createProperty(db, "Amount", "number");
  const due = createProperty(db, "Due", "date");
  const tags = createProperty(db, "Tags", "multiSelect");
  const red = addOption(db, tags, "Red");
  const blue = addOption(db, tags, "Blue");
  const urgent = createProperty(db, "Urgent", "checkbox");
  return { db, status, todo, done, amount, due, tags, red, blue, urgent };
}

const row = (id: string): PageRecord =>
  ({ id, title: id, createdAt: 0, createdBy: null, editedAt: null, editedBy: null }) as PageRecord;

describe("chart settings", () => {
  it("reads what is stored, the defaults otherwise", () => {
    expect(readChart(null)).toEqual(DEFAULT_CHART);
    expect(readChart({ kind: "spiral", measure: "median", bucket: 3 })).toEqual(DEFAULT_CHART);
    expect(readChart({ kind: "pie", donut: true, group: "g", measure: "sum", value: "v" })).toEqual(
      { ...DEFAULT_CHART, kind: "pie", donut: true, group: "g", measure: "sum", value: "v" },
    );
  });

  it("is a view of its own, kept with the view", () => {
    const { db, status } = setup();
    const id = createView(db, "chart");
    setViewChart(db, id, { ...DEFAULT_CHART, kind: "line", group: status });
    const view = readViews(db).find((v) => v.id === id);
    expect(view?.type).toBe("chart");
    expect(readChart(view?.chart).kind).toBe("line");
  });

  it("offers the columns that group and those that measure", () => {
    const { db, status, amount, due, tags, urgent } = setup();
    const { groups, numbers } = chartColumns(readProperties(db));
    expect(groups.map((p) => p.id)).toEqual([status, due, tags, urgent]);
    expect(numbers.map((p) => p.id)).toEqual([amount]);
  });
});

describe("chart data", () => {
  const values = (map: Record<string, Record<string, PropertyValue>>) => (id: string) =>
    new Map(Object.entries(map[id] ?? {}));

  it("counts the rows of each option, the empty ones last", () => {
    const { db, status, todo, done } = setup();
    const rows = ["a", "b", "c", "d"].map(row);
    const data = chartData(
      rows,
      values({ a: { [status]: todo }, b: { [status]: done }, c: { [status]: done } }),
      readProperties(db),
      { ...DEFAULT_CHART, group: status },
    );
    // In the order of the options, as on a kanban.
    const order =
      readProperties(db)
        .get(status)
        ?.options.map((o) => o.id) ?? [];
    expect(data.groups.map((g) => g.key)).toEqual([...order, ""]);
    const count = { [todo]: 1, [done]: 2 } as Record<string, number>;
    expect(data.values).toEqual([[...order.map((id) => count[id]), 1]]);
    expect(data.total).toBe(4);
  });

  it("sums, averages and splits into series; a row counts in each of its options", () => {
    const { db, status, todo, done, amount, tags, red, blue } = setup();
    const rows = ["a", "b", "c"].map(row);
    const v = values({
      a: { [status]: todo, [amount]: 10, [tags]: [red, blue] },
      b: { [status]: done, [amount]: 5, [tags]: [red] },
      c: { [status]: done, [tags]: [blue] },
    });
    const columns = readProperties(db);
    const sum = chartData(rows, v, columns, {
      ...DEFAULT_CHART,
      group: tags,
      measure: "sum",
      value: amount,
    });
    const byName = (data: ReturnType<typeof chartData>, s = 0) =>
      Object.fromEntries(data.groups.map((g, i) => [g.option?.name, data.values[s]?.[i]]));
    expect(byName(sum)).toEqual({ Red: 15, Blue: 10 });
    expect(sum.total).toBe(15);
    const average = chartData(rows, v, columns, {
      ...DEFAULT_CHART,
      kind: "number",
      measure: "average",
      value: amount,
    });
    expect(average.total).toBe(7.5);
    const split = chartData(rows, v, columns, { ...DEFAULT_CHART, group: tags, series: status });
    const doneIndex = split.series.findIndex((s) => s.key === done);
    const todoIndex = split.series.findIndex((s) => s.key === todo);
    expect(byName(split, todoIndex)).toEqual({ Red: 1, Blue: 1 });
    expect(byName(split, doneIndex)).toEqual({ Red: 1, Blue: 1 });
  });

  it("groups dates by period, the empty periods in between included", () => {
    const { db, due } = setup();
    const rows = ["a", "b", "c"].map(row);
    const data = chartData(
      rows,
      values({
        a: { [due]: { start: "2026-01-15" } },
        b: { [due]: { start: "2026-03-02" } },
        c: { [due]: { start: "2026-03-30" } },
      }),
      readProperties(db),
      { ...DEFAULT_CHART, kind: "line", group: due, bucket: "month" },
    );
    expect(data.groups.map((g) => g.key)).toEqual(["2026-01-01", "2026-02-01", "2026-03-01"]);
    expect(data.values).toEqual([[1, 0, 2]]);
  });

  it("starts periods on the right day", () => {
    expect(bucketOf("2026-12-24", "week")).toBe("2026-12-21");
    expect(bucketOf("2026-12-24", "month")).toBe("2026-12-01");
    expect(bucketOf("2026-12-24", "year")).toBe("2026-01-01");
  });

  it("gives checked and unchecked groups", () => {
    const { db, urgent } = setup();
    const data = chartData(
      ["a", "b"].map(row),
      values({ a: { [urgent]: true } }),
      readProperties(db),
      { ...DEFAULT_CHART, kind: "pie", group: urgent },
    );
    expect(data.groups.map((g) => g.key)).toEqual(["true", "false"]);
    expect(data.values).toEqual([[1, 1]]);
  });
});
