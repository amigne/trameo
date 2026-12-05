/**
 * Views of a database other than the table (#17, slice 4): list, board (by a select
 * column), gallery (cards with the row covers) and calendar (by a date column).
 * They show the rows of the view (filters and sorts applied) with its shown columns.
 */

import type { FileHost } from "@trameo/editor";
import { IconGlyph } from "@trameo/editor";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { cn } from "@trameo/ui";
import {
  type DateRange,
  ensureRow,
  type FileValue,
  isImageFile,
  type PageRecord,
  type PropertyRecord,
  type PropertySnapshot,
  type PropertyValue,
  setPropertyValue,
  setViewOption,
  type ViewRecord,
} from "@trameo/workspace";
import { ChevronLeft, ChevronRight, FileText, Plus } from "lucide-react";
import { type DragEvent, type ReactNode, useState } from "react";
import type * as Y from "yjs";
import { dayKey, daysOf, moveToDay } from "./calendar.ts";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { useMembers } from "./people.ts";
import { PersonChip, ValueDisplay } from "./properties.tsx";
import { tagStyle } from "./tags.tsx";
import { newRow } from "./templates.tsx";
import { pageLabel } from "./workspace.tsx";

export interface ViewProps {
  root: Y.Doc;
  db: Y.Doc;
  databaseId: string;
  /** Rows of the view: filtered and sorted. */
  rows: readonly PageRecord[];
  columns: PropertySnapshot;
  /** Columns shown on the cards (the view's hidden columns left out). */
  visible: readonly PropertyRecord[];
  values: (rowId: string) => ReadonlyMap<string, PropertyValue>;
  view: ViewRecord;
  editable: boolean;
  files: FileHost | null;
}

const DRAG_ROW = "application/x-trameo-row";

/** Writes a value of a row (its entry is created on first write). */
function setValue(db: Y.Doc, rowId: string, propertyId: string, value: PropertyValue | undefined) {
  ensureRow(db, rowId);
  setPropertyValue(db, rowId, propertyId, value);
}

/** A new row with some values, opened as a page to be named. */
function addAndOpen(
  root: Y.Doc,
  db: Y.Doc,
  databaseId: string,
  values: Readonly<Record<string, PropertyValue>> = {},
) {
  const id = newRow(root, db, databaseId);
  for (const [property, value] of Object.entries(values)) setValue(db, id, property, value);
  navigateToPage(id);
}

function RowTitle({ row }: { row: PageRecord }) {
  return (
    <span className="flex min-w-0 items-center gap-1.5">
      {row.icon ? (
        <span className="shrink-0 text-[14px] leading-none">
          <IconGlyph icon={row.icon} size={14} />
        </span>
      ) : (
        <FileText className="size-3.5 shrink-0 text-fg-faint" />
      )}
      <span className={cn("truncate font-medium", !row.title.trim() && "text-fg-faint")}>
        {pageLabel(row.title)}
      </span>
    </span>
  );
}

function CardValues({
  row,
  visible,
  values,
  skip,
}: {
  row: PageRecord;
  visible: readonly PropertyRecord[];
  values: ViewProps["values"];
  skip?: string | null;
}) {
  const rowValues = values(row.id);
  const shown = visible.filter((p) => p.id !== skip && rowValues.has(p.id));
  if (shown.length === 0) return null;
  return (
    <div className="flex flex-col gap-1 text-[12px]">
      {shown.map((property) => (
        <div key={property.id} data-card-value={property.name} className="min-w-0">
          <ValueDisplay property={property} value={rowValues.get(property.id)} />
        </div>
      ))}
    </div>
  );
}

/** A card: opens its row; draggable when the view moves rows. */
function Card({
  row,
  children,
  draggable,
  className,
}: {
  row: PageRecord;
  children: ReactNode;
  draggable: boolean;
  className?: string;
}) {
  return (
    // biome-ignore lint/a11y/useSemanticElements: a card holds blocks (cover, values), not only text
    <div
      role="button"
      tabIndex={0}
      data-card={pageLabel(row.title)}
      draggable={draggable}
      onDragStart={(event) => {
        event.dataTransfer.setData(DRAG_ROW, row.id);
        event.dataTransfer.setData("text/plain", pageLabel(row.title));
        event.dataTransfer.effectAllowed = "move";
      }}
      onClick={() => navigateToPage(row.id)}
      onKeyDown={(event) => {
        if (event.key === "Enter") navigateToPage(row.id);
      }}
      className={cn(
        "flex cursor-pointer flex-col gap-1.5 rounded-lg border border-border bg-bg p-2 text-[13px] shadow-sm transition-colors hover:bg-bg-hover focus-visible:outline-2 focus-visible:outline-accent",
        className,
      )}
    >
      {children}
    </div>
  );
}

function rowIdOf(event: DragEvent): string | null {
  const id = event.dataTransfer.getData(DRAG_ROW);
  return id || null;
}

// --- List ---------------------------------------------------------------------------------

export function ListView({ rows, visible, values, root, db, databaseId, editable }: ViewProps) {
  return (
    <div>
      {/* biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists */}
      <ul role="list" aria-label={t("Rows")} className="flex flex-col">
        {rows.map((row) => {
          const rowValues = values(row.id);
          return (
            <li key={row.id} data-row={pageLabel(row.title)} className="border-b border-border">
              <button
                type="button"
                onClick={() => navigateToPage(row.id)}
                className="flex min-h-9 w-full flex-wrap items-center gap-x-3 gap-y-1 rounded-md px-2 py-1 text-left text-[13px] hover:bg-bg-hover"
              >
                <RowTitle row={row} />
                <span className="ml-auto flex flex-wrap items-center gap-2 text-[12px]">
                  {visible
                    .filter((p) => rowValues.has(p.id))
                    .map((p) => (
                      <span key={p.id} data-card-value={p.name}>
                        <ValueDisplay property={p} value={rowValues.get(p.id)} />
                      </span>
                    ))}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {rows.length === 0 && <p className="px-2 py-3 text-fg-faint">{t("No rows.")}</p>}
      {editable && (
        <NewButton onClick={() => addAndOpen(root, db, databaseId)}>{t("New row")}</NewButton>
      )}
    </div>
  );
}

function NewButton({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="mt-1 flex h-8 items-center gap-1.5 rounded-md px-2 text-[13px] text-fg-faint hover:bg-bg-hover hover:text-fg"
    >
      <Plus className="size-3.5" />
      {children}
    </button>
  );
}

/** Column chosen for a board or a calendar: the view's, or the first of the right type. */
function optionColumn(view: ViewProps, key: "group" | "date", types: readonly string[]) {
  const candidates = view.columns.properties.filter((p) => types.includes(p.type));
  const chosen = candidates.find((p) => p.id === view.view[key]) ?? candidates[0] ?? null;
  return { candidates, chosen };
}

function ColumnPicker({
  label,
  candidates,
  chosen,
  editable,
  onChange,
}: {
  label: string;
  candidates: readonly PropertyRecord[];
  chosen: PropertyRecord | null;
  editable: boolean;
  onChange: (id: string) => void;
}) {
  if (!editable || candidates.length < 2) return null;
  return (
    <label className="mb-2 flex items-center gap-2 text-[13px] text-fg-muted">
      {label}
      <select
        className="h-7 rounded-md border border-border bg-bg px-1.5 outline-none focus:border-accent"
        value={chosen?.id ?? ""}
        onChange={(event) => onChange(event.target.value)}
      >
        {candidates.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
  );
}

// --- Board --------------------------------------------------------------------------------

export function BoardView(props: ViewProps) {
  const { rows, visible, values, root, db, databaseId, view, editable } = props;
  const { candidates, chosen: group } = optionColumn(props, "group", ["select", "person"]);
  const members = useMembers();
  const [over, setOver] = useState<string | null>(null);
  if (!group) {
    return (
      <p className="px-2 py-3 text-fg-faint">
        {t("The kanban groups rows by a “Select” or “Person” column: add one to the database.")}
      </p>
    );
  }
  const byPerson = group.type === "person";
  // A row with several people goes in the lane of the first one (#23).
  const laneOf = (row: PageRecord) => {
    const value = values(row.id).get(group.id);
    if (byPerson) return Array.isArray(value) ? ((value[0] as string | undefined) ?? "") : "";
    return typeof value === "string" ? value : "";
  };
  type Lane = {
    id: string;
    name: string;
    option: PropertyRecord["options"][number] | null;
    person: boolean;
  };
  const people = byPerson
    ? [
        ...members.people.map((p) => p.id),
        ...rows.map(laneOf).filter((id) => id && !members.people.some((p) => p.id === id)),
      ]
    : [];
  const lanes: Lane[] = [
    ...(byPerson
      ? [...new Set(people)].map((id) => ({
          id,
          name: members.name(id),
          option: null,
          person: true,
        }))
      : group.options.map((o) => ({ id: o.id, name: o.name, option: o, person: false }))),
    {
      id: "",
      name: t("No {{name}}", { name: group.name.toLowerCase() }),
      option: null,
      person: false,
    },
  ];
  const laneValue = (id: string) => (id ? (byPerson ? [id] : id) : undefined);
  return (
    <div>
      <ColumnPicker
        label={t("Group by")}
        candidates={candidates}
        chosen={group}
        editable={editable}
        onChange={(id) => setViewOption(db, view.id, "group", id)}
      />
      <section className="flex gap-3 overflow-x-auto pb-3" aria-label={t("Kanban")}>
        {lanes.map((lane) => {
          const cards = rows.filter((row) => laneOf(row) === lane.id);
          if (lane.option === null && cards.length === 0 && !editable) return null;
          return (
            <section
              key={lane.id || "none"}
              aria-label={lane.name}
              data-lane={lane.name}
              onDragOver={(event) => {
                if (!editable || !event.dataTransfer.types.includes(DRAG_ROW)) return;
                event.preventDefault();
                setOver(lane.id);
              }}
              onDragLeave={() => setOver(null)}
              onDrop={(event) => {
                setOver(null);
                const id = rowIdOf(event);
                if (!id || !editable) return;
                event.preventDefault();
                setValue(db, id, group.id, laneValue(lane.id));
              }}
              className={cn(
                "flex w-64 shrink-0 flex-col gap-2 rounded-lg bg-bg-subtle p-2",
                over === lane.id && "ring-2 ring-accent",
              )}
            >
              <h3 className="flex items-center gap-2 px-1 text-[13px]">
                {lane.person ? (
                  <PersonChip name={lane.name} />
                ) : lane.option ? (
                  <span
                    className="rounded-md px-2 py-0.5 text-[12px] font-medium"
                    style={tagStyle(lane.option.color)}
                  >
                    {lane.name}
                  </span>
                ) : (
                  <span className="text-fg-muted">{lane.name}</span>
                )}
                <span className="text-[12px] text-fg-faint">{cards.length}</span>
              </h3>
              {cards.map((row) => (
                <Card key={row.id} row={row} draggable={editable}>
                  <RowTitle row={row} />
                  <CardValues row={row} visible={visible} values={values} skip={group.id} />
                </Card>
              ))}
              {editable && (
                <NewButton
                  onClick={() =>
                    addAndOpen(
                      root,
                      db,
                      databaseId,
                      lane.id ? { [group.id]: laneValue(lane.id) as PropertyValue } : {},
                    )
                  }
                >
                  {t("New card")}
                </NewButton>
              )}
            </section>
          );
        })}
      </section>
    </div>
  );
}

// --- Gallery ------------------------------------------------------------------------------

export function GalleryView({
  rows,
  visible,
  values,
  root,
  db,
  databaseId,
  editable,
  files,
  columns,
}: ViewProps) {
  // Without a page cover, a card shows the first image of a files column (#24).
  const fileColumns = columns.properties.filter((p) => p.type === "files");
  const imageOf = (rowId: string) => {
    for (const column of fileColumns) {
      const value = values(rowId).get(column.id);
      const image = Array.isArray(value)
        ? (value as readonly FileValue[]).find(isImageFile)
        : undefined;
      if (image?.fileId) return image.fileId;
    }
    return null;
  };
  return (
    <div>
      <section
        aria-label={t("Gallery")}
        className="grid grid-cols-[repeat(auto-fill,minmax(13rem,1fr))] gap-3"
      >
        {rows.map((row) => {
          const image = row.cover ? null : imageOf(row.id);
          const src = row.cover
            ? (row.cover.url ?? (row.cover.fileId && files ? files.url(row.cover.fileId) : null))
            : image && files
              ? files.url(image)
              : null;
          return (
            <Card key={row.id} row={row} draggable={false} className="overflow-hidden p-0">
              <div className="h-32 w-full bg-bg-subtle">
                {src ? (
                  <img
                    src={src}
                    alt=""
                    referrerPolicy="no-referrer"
                    className="size-full object-cover"
                    style={{ objectPosition: `center ${row.cover?.position ?? 50}%` }}
                  />
                ) : row.icon ? (
                  <div className="grid size-full place-items-center text-[40px]">
                    <IconGlyph icon={row.icon} size={40} strokeWidth={1.5} />
                  </div>
                ) : null}
              </div>
              <div className="flex flex-col gap-1.5 p-2">
                <RowTitle row={row} />
                <CardValues row={row} visible={visible} values={values} />
              </div>
            </Card>
          );
        })}
      </section>
      {rows.length === 0 && <p className="px-2 py-3 text-fg-faint">{t("No rows.")}</p>}
      {editable && (
        <NewButton onClick={() => addAndOpen(root, db, databaseId)}>{t("New row")}</NewButton>
      )}
    </div>
  );
}

// --- Calendar -----------------------------------------------------------------------------

export function CalendarView(props: ViewProps) {
  const { rows, visible, values, root, db, databaseId, view, editable } = props;
  const { candidates, chosen: dateColumn } = optionColumn(props, "date", ["date"]);
  const [month, setMonth] = useState(() => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), 1);
  });
  const [over, setOver] = useState<string | null>(null);
  if (!dateColumn) {
    return (
      <p className="px-2 py-3 text-fg-faint">
        {t("The calendar places rows by a “Date” column: add one to the database.")}
      </p>
    );
  }
  // Weeks from Monday, covering the month.
  const first = new Date(month);
  const offset = (first.getDay() + 6) % 7;
  const start = new Date(first.getFullYear(), first.getMonth(), 1 - offset);
  const days: Date[] = [];
  for (let i = 0; i < 42; i++) {
    days.push(new Date(start.getFullYear(), start.getMonth(), start.getDate() + i));
    if (i >= 34 && days.at(-1)?.getMonth() !== month.getMonth() && i % 7 === 6) break;
  }
  const byDay = new Map<string, PageRecord[]>();
  const undated: PageRecord[] = [];
  for (const row of rows) {
    const covered = daysOf(values(row.id).get(dateColumn.id));
    if (covered.length === 0) undated.push(row);
    for (const day of covered) byDay.set(day, [...(byDay.get(day) ?? []), row]);
  }
  const today = dayKey(new Date());
  // Local dates of the grid, drawn in UTC so that no zone shifts them.
  const formats = { ...currentFormats(), timeZone: "UTC" };
  const monthLabel = dateTimeFormat(formats, { month: "long", year: "numeric" }).format(
    Date.UTC(month.getFullYear(), month.getMonth(), 1),
  );
  const weekdays = Array.from({ length: 7 }, (_, i) =>
    dateTimeFormat(formats, { weekday: "short" }).format(Date.UTC(2024, 0, 1 + i)),
  );
  const shiftMonth = (delta: number) =>
    setMonth(new Date(month.getFullYear(), month.getMonth() + delta, 1));
  return (
    <div>
      <ColumnPicker
        label={t("Date")}
        candidates={candidates}
        chosen={dateColumn}
        editable={editable}
        onChange={(id) => setViewOption(db, view.id, "date", id)}
      />
      <div className="mb-2 flex items-center gap-2">
        <h3 className="text-[15px] font-medium first-letter:uppercase" aria-live="polite">
          {monthLabel}
        </h3>
        <div className="ml-auto flex items-center gap-1">
          <button
            type="button"
            aria-label={t("Previous month")}
            onClick={() => shiftMonth(-1)}
            className="grid size-7 place-items-center rounded hover:bg-bg-hover"
          >
            <ChevronLeft className="size-4" />
          </button>
          <button
            type="button"
            onClick={() => {
              const now = new Date();
              setMonth(new Date(now.getFullYear(), now.getMonth(), 1));
            }}
            className="h-7 rounded px-2 text-[13px] hover:bg-bg-hover"
          >
            {t("Today")}
          </button>
          <button
            type="button"
            aria-label={t("Next month")}
            onClick={() => shiftMonth(1)}
            className="grid size-7 place-items-center rounded hover:bg-bg-hover"
          >
            <ChevronRight className="size-4" />
          </button>
        </div>
      </div>
      <div className="overflow-x-auto">
        <div className="grid min-w-[640px] grid-cols-7 border-t border-l border-border text-[12px]">
          {weekdays.map((name) => (
            <div key={name} className="border-r border-b border-border px-2 py-1 text-fg-faint">
              {name}
            </div>
          ))}
          {days.map((day) => {
            const key = dayKey(day);
            const items = byDay.get(key) ?? [];
            const inMonth = day.getMonth() === month.getMonth();
            return (
              <section
                key={key}
                aria-label={key}
                data-day={key}
                onDragOver={(event) => {
                  if (!editable || !event.dataTransfer.types.includes(DRAG_ROW)) return;
                  event.preventDefault();
                  setOver(key);
                }}
                onDragLeave={() => setOver(null)}
                onDrop={(event) => {
                  setOver(null);
                  const id = rowIdOf(event);
                  if (!id || !editable) return;
                  event.preventDefault();
                  const current = values(id).get(dateColumn.id) as DateRange | undefined;
                  setValue(db, id, dateColumn.id, moveToDay(current, key));
                }}
                className={cn(
                  "group/day flex min-h-24 flex-col gap-1 border-r border-b border-border p-1",
                  !inMonth && "bg-bg-subtle text-fg-faint",
                  over === key && "ring-2 ring-accent ring-inset",
                )}
              >
                <div className="flex items-center">
                  <span
                    className={cn(
                      "grid size-6 place-items-center rounded-full",
                      key === today && "bg-accent text-accent-fg",
                    )}
                  >
                    {day.getDate()}
                  </span>
                  {editable && (
                    <button
                      type="button"
                      aria-label={t("New row on {{date}}", { date: key })}
                      onClick={() =>
                        addAndOpen(root, db, databaseId, { [dateColumn.id]: { start: key } })
                      }
                      className="ml-auto grid size-5 place-items-center rounded text-fg-faint opacity-0 group-hover/day:opacity-100 hover:bg-bg-hover focus-visible:opacity-100 [@media(hover:none)]:opacity-100"
                    >
                      <Plus className="size-3" />
                    </button>
                  )}
                </div>
                {items.map((row) => (
                  <Card
                    key={row.id}
                    row={row}
                    draggable={editable}
                    className="gap-0.5 p-1 text-[12px]"
                  >
                    <RowTitle row={row} />
                    <CardValues row={row} visible={visible} values={values} skip={dateColumn.id} />
                  </Card>
                ))}
              </section>
            );
          })}
        </div>
      </div>
      {undated.length > 0 && (
        <p className="mt-2 text-[12px] text-fg-faint">
          {undated.length === 1
            ? t("1 row without a date")
            : t("{{count}} rows without a date", { count: undated.length })}{" "}
          :{" "}
          {undated.slice(0, 10).map((row, i) => (
            <span key={row.id}>
              {i > 0 && ", "}
              <button type="button" className="underline" onClick={() => navigateToPage(row.id)}>
                {pageLabel(row.title)}
              </button>
            </span>
          ))}
        </p>
      )}
    </div>
  );
}
