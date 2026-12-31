/**
 * Chart view of a database (#103): the rows of the view (its filters applied) grouped by a
 * column and measured, drawn as bars, lines, a pie or a key figure. The settings belong to
 * the view (`charts.ts`); the chart follows the data as it changes.
 */
import { currentFormats, dateTimeFormat, formatNumber as formatLocaleNumber } from "@trameo/i18n";
import { cn } from "@trameo/ui";
import {
  type ChartData,
  type ChartKey,
  type ChartKind,
  type ChartMeasure,
  type ChartSettings,
  chartColumns,
  chartData,
  type DateBucket,
  groupKind,
  type PropertyRecord,
  readChart,
  setViewChart,
} from "@trameo/workspace";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import type { ViewProps } from "./DatabaseViews.tsx";
import { t } from "./i18n.ts";
import { formatNumber } from "./numbers.ts";
import { useMembers } from "./people.ts";
import { TAG_HEX } from "./tags.tsx";

/** Colours of series and slices without an option colour: the tag shades, then more. */
const PALETTE = [
  "#3b5bdb",
  "#2f9e44",
  "#e8590c",
  "#7048e8",
  "#d6336c",
  "#0c8599",
  "#d9a400",
  "#e03131",
  "#5c940d",
  "#862e9c",
];
const HEIGHT = 260;

const KIND_LABEL: Record<ChartKind, () => string> = {
  bar: () => t("Bars"),
  line: () => t("Lines"),
  pie: () => t("Pie"),
  number: () => t("Key figure"),
};
const MEASURE_LABEL: Record<ChartMeasure, () => string> = {
  count: () => t("Number of rows"),
  sum: () => t("Sum"),
  average: () => t("Average"),
  min: () => t("Minimum"),
  max: () => t("Maximum"),
};
const BUCKET_LABEL: Record<DateBucket, () => string> = {
  day: () => t("By day"),
  week: () => t("By week"),
  month: () => t("By month"),
  year: () => t("By year"),
};

/** The settings to draw with: columns that no longer fit replaced by the first that does. */
function effective(
  stored: ChartSettings,
  groups: readonly PropertyRecord[],
  numbers: readonly PropertyRecord[],
): ChartSettings {
  const group = groups.find((p) => p.id === stored.group) ?? groups[0] ?? null;
  const value = numbers.find((p) => p.id === stored.value) ?? numbers[0] ?? null;
  const series = groups.find(
    (p) => p.id === stored.series && p.id !== group?.id && groupKind(p) !== "date",
  );
  return {
    ...stored,
    group: group?.id ?? null,
    value: value?.id ?? null,
    series: series?.id ?? null,
    measure: value ? stored.measure : "count",
  };
}

/** Width of an element, followed as it changes. */
function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(Math.max(200, Math.floor(entry.contentRect.width)));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

/**
 * Round numbers for an axis from `low` to `high`: about four steps; whole steps for a
 * number of rows.
 */
export function ticks(low: number, high: number, whole = false): number[] {
  low = Math.max(low, -1e300);
  high = Math.min(high, 1e300);
  // Steps too small, or too close to one another, for numbers to tell them apart.
  if (!(high - low > Math.max(Math.abs(low), Math.abs(high)) * 1e-9 && high - low > 1e-300)) {
    const middle = low;
    high = middle + Math.max(1, Math.abs(middle) * 1e-6);
  }
  const raw = (high - low) / 4;
  const power = 10 ** Math.floor(Math.log10(raw));
  let step = ([1, 2, 2.5, 5, 10].find((m) => m * power >= raw) ?? 10) * power;
  if (whole) step = Math.max(1, Math.round(step));
  const out: number[] = [];
  // From a multiple of the step at or below `low` to one at or above `high`.
  const first = Math.floor(low / step);
  const last = Math.ceil(high / step);
  for (let i = first; i <= last; i++) out.push(Number((i * step).toPrecision(12)));
  return out;
}

function shorten(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, Math.max(1, max - 1))}…` : text;
}

interface Drawn {
  data: ChartData;
  label: (key: ChartKey, column: PropertyRecord | undefined) => string;
  color: (key: ChartKey, index: number) => string;
  format: (value: number) => string;
  groupColumn: PropertyRecord | undefined;
  seriesColumn: PropertyRecord | undefined;
  width: number;
  /** Whole numbers only (a number of rows): whole steps on the axis. */
  whole: boolean;
}

function Legend({ items }: { items: { name: string; color: string }[] }) {
  if (items.length < 2) return null;
  return (
    <ul className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[12px] text-fg-muted">
      {items.map((item) => (
        <li key={`${item.name}-${item.color}`} className="flex items-center gap-1.5">
          <span
            aria-hidden
            className="inline-block size-2.5 rounded-sm"
            style={{ backgroundColor: item.color }}
          />
          {item.name}
        </li>
      ))}
    </ul>
  );
}

function BarChart({ drawn, horizontal }: { drawn: Drawn; horizontal: boolean }) {
  const { data, label, color, format, groupColumn, seriesColumn, width } = drawn;
  const several = data.series.length > 1;
  // Stacked: positive values above the axis, negative ones below.
  const ends = data.groups.map((_, g) => {
    let up = 0;
    let down = 0;
    for (const series of data.values) {
      const v = series[g] ?? 0;
      if (v >= 0) up += v;
      else down += v;
    }
    return { up, down };
  });
  const scale = ticks(
    Math.min(0, ...ends.map((e) => e.down)),
    Math.max(0, ...ends.map((e) => e.up)),
    drawn.whole,
  );
  const low = scale[0] ?? 0;
  const high = scale.at(-1) ?? 1;
  const groupNames = data.groups.map((g) => label(g, groupColumn));
  const barColor = (s: number, g: number) => {
    if (several) return color(data.series[s] as ChartKey, s);
    const group = data.groups[g] as ChartKey;
    return group.option ? color(group, g) : PALETTE[0];
  };
  const tip = (s: number, g: number, v: number) =>
    several
      ? t("{{name}}: {{value}}", {
          name: `${groupNames[g]} · ${label(data.series[s] as ChartKey, seriesColumn)}`,
          value: format(v),
        })
      : t("{{name}}: {{value}}", { name: groupNames[g], value: format(v) });

  if (horizontal) {
    const left = Math.min(160, Math.max(60, width * 0.28));
    const row = 26;
    const height = data.groups.length * row + 28;
    const span = width - left - 16;
    const x = (v: number) => left + ((v - low) / (high - low)) * span;
    return (
      <svg width={width} height={height} aria-hidden className="block">
        {scale.map((v) => (
          <g key={v}>
            <line x1={x(v)} x2={x(v)} y1={0} y2={height - 22} className="stroke-border" />
            <text x={x(v)} y={height - 6} textAnchor="middle" className="fill-fg-faint text-[11px]">
              {format(v)}
            </text>
          </g>
        ))}
        {data.groups.map((group, g) => {
          let up = 0;
          let down = 0;
          return (
            <g key={group.key || "none"}>
              <text
                x={left - 8}
                y={g * row + row / 2 + 4}
                textAnchor="end"
                className="fill-fg-muted text-[12px]"
              >
                {shorten(groupNames[g] ?? "", Math.floor(left / 7))}
              </text>
              {data.values.map((series, s) => {
                const v = series[g] ?? 0;
                if (v === 0) return null;
                const from = v >= 0 ? up : down;
                if (v >= 0) up += v;
                else down += v;
                const a = x(from);
                const b = x(from + v);
                return (
                  <rect
                    // biome-ignore lint/suspicious/noArrayIndexKey: one bar per series.
                    key={s}
                    x={Math.min(a, b)}
                    y={g * row + 4}
                    width={Math.max(1, Math.abs(b - a))}
                    height={row - 8}
                    rx={3}
                    fill={barColor(s, g)}
                  >
                    <title>{tip(s, g, v)}</title>
                  </rect>
                );
              })}
            </g>
          );
        })}
      </svg>
    );
  }

  const left = 52;
  const bottom = 34;
  const top = 10;
  const span = width - left - 12;
  const y = (v: number) => top + (1 - (v - low) / (high - low)) * (HEIGHT - top - bottom);
  const slot = span / Math.max(1, data.groups.length);
  const barWidth = Math.max(2, Math.min(48, slot * 0.7));
  // Labels under the bars, every one when there is room.
  const every = Math.max(1, Math.ceil(70 / slot));
  return (
    <svg width={width} height={HEIGHT} aria-hidden className="block">
      {scale.map((v) => (
        <g key={v}>
          <line x1={left} x2={width - 8} y1={y(v)} y2={y(v)} className="stroke-border" />
          <text x={left - 6} y={y(v) + 4} textAnchor="end" className="fill-fg-faint text-[11px]">
            {format(v)}
          </text>
        </g>
      ))}
      {data.groups.map((group, g) => {
        const cx = left + slot * g + slot / 2;
        let up = 0;
        let down = 0;
        return (
          <g key={group.key || "none"}>
            {data.values.map((series, s) => {
              const v = series[g] ?? 0;
              if (v === 0) return null;
              const from = v >= 0 ? up : down;
              if (v >= 0) up += v;
              else down += v;
              const a = y(from);
              const b = y(from + v);
              return (
                <rect
                  // biome-ignore lint/suspicious/noArrayIndexKey: one bar per series.
                  key={s}
                  x={cx - barWidth / 2}
                  y={Math.min(a, b)}
                  width={barWidth}
                  height={Math.max(1, Math.abs(b - a))}
                  rx={3}
                  fill={barColor(s, g)}
                >
                  <title>{tip(s, g, v)}</title>
                </rect>
              );
            })}
            {g % every === 0 && (
              <text
                x={cx}
                y={HEIGHT - bottom + 16}
                textAnchor="middle"
                className="fill-fg-muted text-[12px]"
              >
                {shorten(groupNames[g] ?? "", Math.max(3, Math.floor((slot * every) / 7)))}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

function LineChart({ drawn, area }: { drawn: Drawn; area: boolean }) {
  const { data, label, color, format, groupColumn, seriesColumn, width } = drawn;
  const all = data.values.flat().filter((v): v is number => v !== null);
  const scale = ticks(Math.min(0, ...all), Math.max(0, ...all), drawn.whole);
  const low = scale[0] ?? 0;
  const high = scale.at(-1) ?? 1;
  const left = 52;
  const bottom = 34;
  const top = 10;
  const span = width - left - 20;
  const n = data.groups.length;
  const x = (g: number) => left + 8 + (n <= 1 ? span / 2 : (g / (n - 1)) * (span - 8));
  const y = (v: number) => top + (1 - (v - low) / (high - low)) * (HEIGHT - top - bottom);
  const every = Math.max(1, Math.ceil(80 / (span / Math.max(1, n))));
  const groupNames = data.groups.map((g) => label(g, groupColumn));
  return (
    <svg width={width} height={HEIGHT} aria-hidden className="block">
      {scale.map((v) => (
        <g key={v}>
          <line x1={left} x2={width - 8} y1={y(v)} y2={y(v)} className="stroke-border" />
          <text x={left - 6} y={y(v) + 4} textAnchor="end" className="fill-fg-faint text-[11px]">
            {format(v)}
          </text>
        </g>
      ))}
      {data.groups.map(
        (group, g) =>
          g % every === 0 && (
            <text
              key={group.key || "none"}
              x={x(g)}
              y={HEIGHT - bottom + 16}
              textAnchor="middle"
              className="fill-fg-muted text-[12px]"
            >
              {shorten(groupNames[g] ?? "", Math.max(4, Math.floor((span / n) * every) / 7))}
            </text>
          ),
      )}
      {data.values.map((series, s) => {
        const points = series
          .map((v, g) => (v === null ? null : ([x(g), y(v)] as const)))
          .filter((p): p is readonly [number, number] => p !== null);
        if (points.length === 0) return null;
        const stroke = color(data.series[s] as ChartKey, s);
        const path = points.map(([px, py], i) => `${i ? "L" : "M"}${px},${py}`).join(" ");
        const first = points[0] as readonly [number, number];
        const last = points.at(-1) as readonly [number, number];
        return (
          // biome-ignore lint/suspicious/noArrayIndexKey: one line per series.
          <g key={s}>
            {area && (
              <path
                d={`${path} L${last[0]},${y(Math.max(low, 0))} L${first[0]},${y(Math.max(low, 0))} Z`}
                fill={stroke}
                opacity={0.18}
              />
            )}
            <path d={path} fill="none" stroke={stroke} strokeWidth={2} />
            {series.map((v, g) =>
              v === null ? null : (
                // biome-ignore lint/suspicious/noArrayIndexKey: one point per group.
                <circle key={g} cx={x(g)} cy={y(v)} r={3} fill={stroke}>
                  <title>
                    {data.series.length > 1
                      ? t("{{name}}: {{value}}", {
                          name: `${groupNames[g]} · ${label(data.series[s] as ChartKey, seriesColumn)}`,
                          value: format(v),
                        })
                      : t("{{name}}: {{value}}", { name: groupNames[g], value: format(v) })}
                  </title>
                </circle>
              ),
            )}
          </g>
        );
      })}
    </svg>
  );
}

function PieChart({ drawn, donut }: { drawn: Drawn; donut: boolean }) {
  const { data, label, color, format, groupColumn } = drawn;
  const slices = data.groups
    .map((group, g) => ({ group, g, value: data.values[0]?.[g] ?? 0 }))
    .filter((s) => (s.value ?? 0) > 0) as { group: ChartKey; g: number; value: number }[];
  const sum = slices.reduce((a, s) => a + s.value, 0);
  const size = Math.min(HEIGHT - 20, 220);
  const r = size / 2;
  const inner = donut ? r * 0.58 : 0;
  let angle = -Math.PI / 2;
  const point = (radius: number, a: number) => [r + radius * Math.cos(a), r + radius * Math.sin(a)];
  return (
    <div className="flex flex-wrap items-center gap-6">
      <svg width={size} height={size} aria-hidden className="block shrink-0">
        {slices.map((slice) => {
          const sweep = (slice.value / sum) * Math.PI * 2;
          const start = angle;
          const end = angle + sweep;
          angle = end;
          const large = sweep > Math.PI ? 1 : 0;
          const fill = color(slice.group, slice.g);
          const name = label(slice.group, groupColumn);
          const share = `${Math.round((slice.value / sum) * 100)} %`;
          if (slices.length === 1) {
            return (
              <g key={slice.group.key || "none"}>
                <circle cx={r} cy={r} r={r} fill={fill} />
                {donut && <circle cx={r} cy={r} r={inner} className="fill-bg" />}
                <title>
                  {t("{{name}}: {{value}} ({{share}})", {
                    name,
                    value: format(slice.value),
                    share,
                  })}
                </title>
              </g>
            );
          }
          const [x1, y1] = point(r, start);
          const [x2, y2] = point(r, end);
          const [x3, y3] = point(inner, end);
          const [x4, y4] = point(inner, start);
          const d = donut
            ? `M${x1},${y1} A${r},${r} 0 ${large} 1 ${x2},${y2} L${x3},${y3} A${inner},${inner} 0 ${large} 0 ${x4},${y4} Z`
            : `M${r},${r} L${x1},${y1} A${r},${r} 0 ${large} 1 ${x2},${y2} Z`;
          return (
            <path
              key={slice.group.key || "none"}
              d={d}
              fill={fill}
              className="stroke-bg"
              strokeWidth={1.5}
            >
              <title>
                {t("{{name}}: {{value}} ({{share}})", { name, value: format(slice.value), share })}
              </title>
            </path>
          );
        })}
        {donut && (
          <text x={r} y={r + 6} textAnchor="middle" className="fill-fg text-[18px] font-semibold">
            {format(sum)}
          </text>
        )}
      </svg>
      <ul className="flex min-w-0 flex-col gap-1 text-[13px]">
        {slices.map((slice) => (
          <li key={slice.group.key || "none"} className="flex items-center gap-2">
            <span
              aria-hidden
              className="inline-block size-2.5 shrink-0 rounded-sm"
              style={{ backgroundColor: color(slice.group, slice.g) }}
            />
            <span className="truncate">{label(slice.group, groupColumn)}</span>
            <span className="ml-auto pl-3 text-fg-muted tabular-nums">
              {format(slice.value)} · {Math.round((slice.value / sum) * 100)} %
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Select({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <label htmlFor={id} className="flex items-center gap-1.5">
      <span className="text-fg-muted">{label}</span>
      <select
        id={id}
        // Named by its label alone, not by the options inside the label.
        aria-label={label}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="h-7 max-w-44 rounded-md border border-border bg-bg px-1.5 outline-none focus:border-accent"
      >
        {children}
      </select>
    </label>
  );
}

function Toggle({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <label className="flex items-center gap-1.5">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="text-fg-muted">{label}</span>
    </label>
  );
}

function ChartSettingsBar({
  settings,
  groups,
  numbers,
  onChange,
}: {
  settings: ChartSettings;
  groups: readonly PropertyRecord[];
  numbers: readonly PropertyRecord[];
  onChange: (next: ChartSettings) => void;
}) {
  const set = (change: Partial<ChartSettings>) => onChange({ ...settings, ...change });
  const group = groups.find((p) => p.id === settings.group);
  return (
    <fieldset
      className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-[13px]"
      aria-label={t("Chart settings")}
    >
      <Select
        label={t("Chart")}
        value={settings.kind}
        onChange={(kind) => set({ kind: kind as ChartKind })}
      >
        {(["bar", "line", "pie", "number"] as const).map((kind) => (
          <option key={kind} value={kind}>
            {KIND_LABEL[kind]()}
          </option>
        ))}
      </Select>
      {settings.kind !== "number" && groups.length > 0 && (
        <Select
          label={t("Group by")}
          value={settings.group ?? ""}
          onChange={(id) => set({ group: id })}
        >
          {groups.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
      )}
      {settings.kind !== "number" && group && groupKind(group) === "date" && (
        <Select
          label={t("Period")}
          value={settings.bucket}
          onChange={(bucket) => set({ bucket: bucket as DateBucket })}
        >
          {(["day", "week", "month", "year"] as const).map((bucket) => (
            <option key={bucket} value={bucket}>
              {BUCKET_LABEL[bucket]()}
            </option>
          ))}
        </Select>
      )}
      {(settings.kind === "bar" || settings.kind === "line") && (
        <Select
          label={t("Split by")}
          value={settings.series ?? ""}
          onChange={(id) => set({ series: id || null })}
        >
          <option value="">{t("Nothing")}</option>
          {groups
            .filter((p) => p.id !== settings.group && groupKind(p) !== "date")
            .map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
        </Select>
      )}
      <Select
        label={t("Measure")}
        value={settings.measure}
        onChange={(measure) => set({ measure: measure as ChartMeasure })}
      >
        {(["count", "sum", "average", "min", "max"] as const)
          .filter((m) => m === "count" || numbers.length > 0)
          .map((m) => (
            <option key={m} value={m}>
              {MEASURE_LABEL[m]()}
            </option>
          ))}
      </Select>
      {settings.measure !== "count" && (
        <Select label={t("Of")} value={settings.value ?? ""} onChange={(id) => set({ value: id })}>
          {numbers.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
      )}
      {settings.kind === "bar" && (
        <Toggle
          label={t("Horizontal")}
          checked={settings.horizontal}
          onChange={(horizontal) => set({ horizontal })}
        />
      )}
      {settings.kind === "line" && (
        <Toggle label={t("Filled")} checked={settings.area} onChange={(area) => set({ area })} />
      )}
      {settings.kind === "pie" && (
        <Toggle label={t("Ring")} checked={settings.donut} onChange={(donut) => set({ donut })} />
      )}
    </fieldset>
  );
}

export function ChartView(props: ViewProps) {
  const { rows, values, columns, view, db, editable } = props;
  const members = useMembers();
  const { ref, width } = useWidth();
  const { groups, numbers } = chartColumns(columns);
  const stored = readChart(view.chart);
  const settings = effective(stored, groups, numbers);
  const data = chartData(rows, values, columns, settings);
  const groupColumn = settings.group ? columns.get(settings.group) : undefined;
  const seriesColumn = settings.series ? columns.get(settings.series) : undefined;
  const valueColumn = settings.value ? columns.get(settings.value) : undefined;
  const canChange = props.viewEditable ?? editable;
  const formats = currentFormats();

  const format = (v: number) =>
    settings.measure === "count"
      ? formatLocaleNumber(v, formats, { maximumFractionDigits: 0 })
      : settings.measure === "average"
        ? formatLocaleNumber(v, formats, { maximumFractionDigits: 2 })
        : formatNumber(v, valueColumn?.numberFormat ?? "plain", formats);
  const dateLabel = (day: string) => {
    const date = new Date(`${day}T00:00:00Z`);
    const options: Intl.DateTimeFormatOptions =
      settings.bucket === "year"
        ? { year: "numeric", timeZone: "UTC" }
        : settings.bucket === "month"
          ? { month: "short", year: "numeric", timeZone: "UTC" }
          : { dateStyle: "medium", timeZone: "UTC" };
    const text = dateTimeFormat(formats, options).format(date);
    return settings.bucket === "week" ? t("Week of {{date}}", { date: text }) : text;
  };
  const label = (key: ChartKey, column: PropertyRecord | undefined): string => {
    switch (key.kind) {
      case "option":
      case "options":
        return key.option?.name ?? "";
      case "person":
        return members.name(key.key);
      case "checkbox":
        return key.key === "true" ? t("Checked") : t("Not checked");
      case "date":
        return dateLabel(key.key);
      case "none":
        return t("No {{name}}", { name: (column?.name ?? "").toLowerCase() });
      case "all":
        return measureName;
    }
  };
  const color = (key: ChartKey, index: number) =>
    key.option ? TAG_HEX[key.option.color] : (PALETTE[index % PALETTE.length] as string);
  const measureName =
    settings.measure === "count"
      ? t("Number of rows")
      : t("{{measure}} of {{name}}", {
          measure: MEASURE_LABEL[settings.measure](),
          name: valueColumn?.name ?? "",
        });
  const drawn: Drawn = {
    data,
    label,
    color,
    format,
    groupColumn,
    seriesColumn,
    width,
    whole: settings.measure === "count",
  };
  const needsGroup = settings.kind !== "number" && !groupColumn;

  let chart: ReactNode;
  if (needsGroup) {
    chart = (
      <p className="px-2 py-3 text-fg-faint">
        {t(
          "A chart groups rows by a “Select”, “Multi-select”, “Person”, “Checkbox” or “Date” column: add one to the database, or show a key figure.",
        )}
      </p>
    );
  } else if (settings.kind === "number") {
    chart = (
      <div className="flex flex-col gap-1 px-1 py-3">
        <span className="text-[40px] leading-none font-semibold tabular-nums">
          {data.total === null ? "—" : format(data.total)}
        </span>
        <span className="text-[13px] text-fg-muted">{measureName}</span>
      </div>
    );
  } else if (data.rows === 0) {
    chart = <p className="px-2 py-3 text-fg-faint">{t("No row to show.")}</p>;
  } else if (settings.kind === "pie") {
    chart = <PieChart drawn={drawn} donut={settings.donut} />;
  } else if (settings.kind === "line") {
    chart = <LineChart drawn={drawn} area={settings.area} />;
  } else {
    chart = <BarChart drawn={drawn} horizontal={settings.horizontal} />;
  }
  const legend =
    (settings.kind === "bar" || settings.kind === "line") && data.series.length > 1
      ? data.series.map((s, i) => ({ name: label(s, seriesColumn), color: color(s, i) }))
      : [];

  return (
    <div>
      {canChange && (
        <ChartSettingsBar
          settings={settings}
          groups={groups}
          numbers={numbers}
          onChange={(next) => setViewChart(props.viewDoc ?? db, view.id, next)}
        />
      )}
      <figure ref={ref} className={cn("m-0 min-w-0")} aria-label={view.name}>
        {chart}
        <Legend items={legend} />
        {!needsGroup && settings.kind !== "number" && (
          // The figures of the chart, for screen readers.
          <table className="sr-only">
            <caption>{measureName}</caption>
            <thead>
              <tr>
                <th scope="col">{groupColumn?.name}</th>
                {data.series.map((s, i) => (
                  // biome-ignore lint/suspicious/noArrayIndexKey: one column per series.
                  <th key={i} scope="col">
                    {label(s, seriesColumn)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.groups.map((g, gi) => (
                <tr key={g.key || "none"}>
                  <th scope="row">{label(g, groupColumn)}</th>
                  {data.values.map((series, si) => (
                    // biome-ignore lint/suspicious/noArrayIndexKey: one cell per series.
                    <td key={si}>{series[gi] === null ? "" : format(series[gi] as number)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </figure>
    </div>
  );
}
