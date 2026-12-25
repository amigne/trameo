/**
 * Charts of a database (#103): a view of type `chart` keeps its settings in `chart` (JSON,
 * replaced as a whole). The rows of the view (filters applied) are grouped by a column, and
 * optionally split by a second one into series; each group shows a measure: the number of
 * rows, or the sum, average, minimum or maximum of a number column.
 *
 *   kind        bar | line | pie | number
 *   horizontal  boolean    bars only: from the left
 *   area        boolean    lines only: filled below
 *   donut       boolean    pie only: a ring
 *   group       string     column the rows are grouped by (bar, line, pie)
 *   bucket      string     a date column grouped by day, week, month or year
 *   series      string     bars and lines: a second column splitting each group
 *   measure     string     count | sum | average | min | max
 *   value       string     number column summed, averaged… (all but count)
 */
import type * as Y from "yjs";
import {
  columnValueType,
  type OptionRecord,
  type PropertyRecord,
  type PropertySnapshot,
  type PropertyValue,
} from "./properties.ts";
import type { PageRecord } from "./schema.ts";
import { cell, dayOf, viewsOf } from "./views.ts";

export const CHART_KINDS = ["bar", "line", "pie", "number"] as const;
export type ChartKind = (typeof CHART_KINDS)[number];
export const CHART_MEASURES = ["count", "sum", "average", "min", "max"] as const;
export type ChartMeasure = (typeof CHART_MEASURES)[number];
export const DATE_BUCKETS = ["day", "week", "month", "year"] as const;
export type DateBucket = (typeof DATE_BUCKETS)[number];

export interface ChartSettings {
  readonly kind: ChartKind;
  readonly horizontal: boolean;
  readonly area: boolean;
  readonly donut: boolean;
  readonly group: string | null;
  readonly bucket: DateBucket;
  readonly series: string | null;
  readonly measure: ChartMeasure;
  readonly value: string | null;
}

export const DEFAULT_CHART: ChartSettings = {
  kind: "bar",
  horizontal: false,
  area: false,
  donut: false,
  group: null,
  bucket: "month",
  series: null,
  measure: "count",
  value: null,
};

const oneOf = <T extends string>(list: readonly T[], value: unknown, fallback: T): T =>
  (list as readonly unknown[]).includes(value) ? (value as T) : fallback;

const idOrNull = (value: unknown) =>
  typeof value === "string" && value.length > 0 && value.length <= 200 ? value : null;

/** The settings of a chart as stored; anything unknown gives the default. */
export function readChart(raw: unknown): ChartSettings {
  if (raw === null || typeof raw !== "object" || Array.isArray(raw)) return DEFAULT_CHART;
  const r = raw as Record<string, unknown>;
  return {
    kind: oneOf(CHART_KINDS, r.kind, DEFAULT_CHART.kind),
    horizontal: r.horizontal === true,
    area: r.area === true,
    donut: r.donut === true,
    group: idOrNull(r.group),
    bucket: oneOf(DATE_BUCKETS, r.bucket, DEFAULT_CHART.bucket),
    series: idOrNull(r.series),
    measure: oneOf(CHART_MEASURES, r.measure, DEFAULT_CHART.measure),
    value: idOrNull(r.value),
  };
}

/** Writes the settings of a chart view (the default view becomes a view on its first change). */
export function setViewChart(db: Y.Doc, viewId: string, settings: ChartSettings): void {
  db.transact(() => {
    const entry = viewsOf(db).get(viewId);
    if (entry) entry.set("chart", { ...settings });
  });
}

/** How a column groups rows; null when it cannot. */
export type GroupKind = "option" | "options" | "person" | "checkbox" | "date";

export function groupKind(property: PropertyRecord): GroupKind | null {
  switch (columnValueType(property)) {
    case "select":
      return "option";
    case "multiSelect":
      return "options";
    case "person":
      return "person";
    case "checkbox":
      return "checkbox";
    case "date":
      return "date";
    default:
      return null;
  }
}

/** Columns rows can be grouped by, and number columns a measure can read. */
export function chartColumns(columns: PropertySnapshot): {
  groups: PropertyRecord[];
  numbers: PropertyRecord[];
} {
  return {
    groups: columns.properties.filter((p) => groupKind(p) !== null),
    numbers: columns.properties.filter((p) => columnValueType(p) === "number"),
  };
}

/** A group (or a series): its key, and what names it. */
export interface ChartKey {
  readonly key: string;
  readonly kind: GroupKind | "none" | "all";
  /** The option, for a select column. */
  readonly option: OptionRecord | null;
}

export interface ChartData {
  /** Groups along the axis (or the slices of a pie), in order. */
  readonly groups: readonly ChartKey[];
  /** Series: one, unless split by a second column. */
  readonly series: readonly ChartKey[];
  /** `values[s][g]`: the measure of series `s` in group `g` (null: no number to measure). */
  readonly values: readonly (readonly (number | null)[])[];
  /** The measure over all the rows (the number shown by a key figure). */
  readonly total: number | null;
  /** Rows the chart reads. */
  readonly rows: number;
}

/** Monday of the ISO week of a day `YYYY-MM-DD`. */
function weekStart(day: string): string {
  const d = new Date(`${day}T00:00:00Z`);
  const offset = (d.getUTCDay() + 6) % 7;
  d.setUTCDate(d.getUTCDate() - offset);
  return d.toISOString().slice(0, 10);
}

/** First day of the period of a day: `YYYY-MM-DD`, its Monday, `YYYY-MM-01` or `YYYY-01-01`. */
export function bucketOf(day: string, bucket: DateBucket): string {
  switch (bucket) {
    case "day":
      return day;
    case "week":
      return weekStart(day);
    case "month":
      return `${day.slice(0, 7)}-01`;
    case "year":
      return `${day.slice(0, 4)}-01-01`;
  }
}

/** The next period after `start` (a period's first day). */
function nextBucket(start: string, bucket: DateBucket): string {
  const d = new Date(`${start}T00:00:00Z`);
  if (bucket === "day") d.setUTCDate(d.getUTCDate() + 1);
  else if (bucket === "week") d.setUTCDate(d.getUTCDate() + 7);
  else if (bucket === "month") d.setUTCMonth(d.getUTCMonth() + 1);
  else d.setUTCFullYear(d.getUTCFullYear() + 1);
  return d.toISOString().slice(0, 10);
}

/** At most this many periods between the first and the last: the empty ones are shown. */
const MAX_PERIODS = 400;

/** Keys of a row in a grouping column: none (empty), one, or several (multi-select, people). */
function keysOf(
  kind: GroupKind,
  value: PropertyValue | undefined,
  bucket: DateBucket,
): readonly string[] {
  switch (kind) {
    case "option":
      return typeof value === "string" && value ? [value] : [];
    case "options":
    case "person":
      return Array.isArray(value) ? [...new Set(value.filter((v) => typeof v === "string"))] : [];
    case "checkbox":
      return [value === true ? "true" : "false"];
    case "date": {
      const day = dayOf(value);
      return day ? [bucketOf(day, bucket)] : [];
    }
  }
}

/** A measure of some numbers; the count of rows for `count`. */
function measureOf(measure: ChartMeasure, rows: number, numbers: readonly number[]): number | null {
  if (measure === "count") return rows;
  if (numbers.length === 0) return null;
  switch (measure) {
    case "sum":
      return numbers.reduce((a, b) => a + b, 0);
    case "average":
      return numbers.reduce((a, b) => a + b, 0) / numbers.length;
    case "min":
      return numbers.reduce((a, b) => Math.min(a, b));
    case "max":
      return numbers.reduce((a, b) => Math.max(a, b));
  }
}

const EMPTY = "";

/**
 * The data of a chart: the rows of the view grouped, split into series and measured. A row
 * with several options or people counts in each; a row without a value goes in the empty
 * group. Groups of a select column follow its options; dates follow the calendar, the
 * empty periods in between included.
 */
export function chartData(
  rows: readonly PageRecord[],
  values: (rowId: string) => ReadonlyMap<string, PropertyValue>,
  columns: PropertySnapshot,
  settings: ChartSettings,
): ChartData {
  const number = (row: PageRecord): number | null => {
    if (settings.measure === "count" || !settings.value) return null;
    const v = cell(row, values(row.id), settings.value, columns);
    return typeof v === "number" && Number.isFinite(v) ? v : null;
  };
  const all = rows.map(number).filter((n): n is number => n !== null);
  const total = measureOf(settings.measure, rows.length, all);
  const groupColumn =
    settings.kind === "number" || !settings.group ? undefined : columns.get(settings.group);
  const groupBy = groupColumn ? groupKind(groupColumn) : null;
  const seriesColumn =
    (settings.kind === "bar" || settings.kind === "line") && settings.series
      ? columns.get(settings.series)
      : undefined;
  const seriesKind = seriesColumn ? groupKind(seriesColumn) : null;
  const splitBy = seriesKind === "date" ? null : seriesKind;

  const keyed = rows.map((row) => {
    const v = values(row.id);
    const groups =
      groupColumn && groupBy
        ? keysOf(groupBy, cell(row, v, groupColumn.id, columns), settings.bucket)
        : ["all"];
    const series =
      seriesColumn && splitBy
        ? keysOf(splitBy, cell(row, v, seriesColumn.id, columns), settings.bucket)
        : ["all"];
    return {
      groups: groups.length > 0 ? groups : [EMPTY],
      series: series.length > 0 ? series : [EMPTY],
      number: number(row),
    };
  });

  const order = (
    kind: GroupKind | null,
    column: PropertyRecord | undefined,
    found: Set<string>,
  ): ChartKey[] => {
    if (!kind || !column) return [{ key: "all", kind: "all", option: null }];
    const keys: ChartKey[] = [];
    if (kind === "option" || kind === "options") {
      for (const option of column.options) {
        keys.push({ key: option.id, kind, option });
      }
      // Options removed since: their rows go in the empty group.
    } else if (kind === "checkbox") {
      keys.push({ key: "true", kind, option: null }, { key: "false", kind, option: null });
    } else if (kind === "date") {
      const days = [...found].filter((k) => k !== EMPTY).sort();
      const first = days[0];
      const last = days.at(-1);
      if (first && last) {
        let at = first;
        for (let i = 0; at <= last && i < MAX_PERIODS; i++) {
          keys.push({ key: at, kind, option: null });
          at = nextBucket(at, settings.bucket);
        }
        const listed = new Set(keys.map((k) => k.key));
        for (const day of days) {
          if (!listed.has(day)) keys.push({ key: day, kind, option: null });
        }
        keys.sort((a, b) => (a.key < b.key ? -1 : 1));
      }
    } else {
      for (const key of [...found].filter((k) => k !== EMPTY).sort()) {
        keys.push({ key, kind, option: null });
      }
    }
    if (found.has(EMPTY) || (kind === "option" && keys.length === 0)) {
      keys.push({ key: EMPTY, kind: "none", option: null });
    }
    return keys;
  };

  const known = (kind: GroupKind | null, column: PropertyRecord | undefined, key: string) =>
    !(kind === "option" || kind === "options") ||
    key === EMPTY ||
    (column?.options.some((o) => o.id === key) ?? false);
  // A removed option counts as empty.
  for (const row of keyed) {
    row.groups = row.groups.map((k) => (known(groupBy, groupColumn, k) ? k : EMPTY));
    row.series = row.series.map((k) => (known(splitBy, seriesColumn, k) ? k : EMPTY));
  }
  const groups = order(groupBy, groupColumn, new Set(keyed.flatMap((r) => r.groups)));
  const series = order(splitBy, seriesColumn, new Set(keyed.flatMap((r) => r.series)));
  const groupIndex = new Map(groups.map((g, i) => [g.key, i]));
  const seriesIndex = new Map(series.map((s, i) => [s.key, i]));
  const counts = series.map(() => groups.map(() => 0));
  const numbers = series.map(() => groups.map((): number[] => []));
  for (const row of keyed) {
    for (const s of new Set(row.series)) {
      for (const g of new Set(row.groups)) {
        const si = seriesIndex.get(s);
        const gi = groupIndex.get(g);
        if (si === undefined || gi === undefined) continue;
        (counts[si] as number[])[gi] = ((counts[si] as number[])[gi] ?? 0) + 1;
        if (row.number !== null) numbers[si]?.[gi]?.push(row.number);
      }
    }
  }
  return {
    groups,
    series,
    values: series.map((_, si) =>
      groups.map((_, gi) =>
        measureOf(settings.measure, counts[si]?.[gi] ?? 0, numbers[si]?.[gi] ?? []),
      ),
    ),
    total,
    rows: rows.length,
  };
}
