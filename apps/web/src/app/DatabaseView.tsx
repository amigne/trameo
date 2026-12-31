/**
 * A database as a table (#17, slice 1): a title column and the property columns of the
 * database document, cells edited in place, rows opened as pages.
 */

import {
  type DatabaseEmbedProps,
  type DatabaseHost,
  type FileHost,
  IconGlyph,
} from "@trameo/editor";
import { Button, cn, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@trameo/ui";
import {
  applyView,
  copyDefinition,
  createColumn,
  createDatabase,
  databaseRows,
  ensureRow,
  formulaErrorOf,
  MIN_WIDTH,
  moveColumn,
  orderColumns,
  type PageRecord,
  type PropertySnapshot,
  pagesOf,
  purgePage,
  rawValues,
  replaceText,
  restorePage,
  setColumnWidth,
  setDescription,
  setIcon,
  setPropertyValue,
  setViewHidden,
  TITLE_COLUMN,
  titleText,
  type ViewRecord,
  type ViewType,
} from "@trameo/workspace";
import {
  Copy,
  CopyPlus,
  FileCode,
  FileSpreadsheet,
  FileText,
  Import,
  Link,
  ListFilter,
  Maximize2,
  MoreHorizontal,
  Plus,
  Table2,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import * as Y from "yjs";
import { AiAccessChoice } from "./ai-access.tsx";
import { useInstance } from "./api.ts";
import { BlockViewsMenu, startingViews, useBlockViews } from "./block-views.tsx";
import { ViewBoundary } from "./boundaries.tsx";
import { ChartView } from "./ChartView.tsx";
import { CsvImportDialog } from "./CsvImportDialog.tsx";
import { copyPageLink } from "./copy-link.ts";
import { DatabaseViewBar, useViews } from "./DatabaseViewBar.tsx";
import {
  BoardView,
  CalendarView,
  GalleryView,
  ListView,
  RecordView,
  type ViewProps,
} from "./DatabaseViews.tsx";
import { DescriptionInput } from "./DescriptionInput.tsx";
import { deleteItems } from "./delete-items.ts";
import { useDocumentTitle } from "./document-title.ts";
import { duplicateAndOpen } from "./duplicate.ts";
import { ExportDialog } from "./ExportDialog.tsx";
import { useFileHost } from "./files.ts";
import { Header } from "./Header.tsx";
import { t } from "./i18n.ts";
import { useMoment } from "./moment.ts";
import { MoveToDialog } from "./moves.tsx";
import { navigateToPage } from "./navigation.ts";
import { AddCoverButton, CoverBanner } from "./PageCover.tsx";
import { IconHeader } from "./PageIcon.tsx";
import { usePageTitles } from "./page-titles.ts";
import { PageWidthChoice, widthClass } from "./page-width.tsx";
import { useMembers } from "./people.ts";
import { AddProperty, PropertyName, ValueEditor } from "./properties.tsx";
import { RowsOfferedDialog } from "./RowsOffered.tsx";
import { useReverseColumns } from "./reverse-columns.ts";
import { useDocument } from "./sync.ts";
import { TitleInput } from "./TitleInput.tsx";
import { TrashBanner } from "./TrashBanner.tsx";
import { newRow, RowTemplatesMenu } from "./templates.tsx";
import { titleFocused, wantsTitleFocus } from "./ui-state.ts";
import { pageLabel, useProperties, useWorkspace } from "./workspace.tsx";

/** View types this version shows. */
const VIEW_TYPES_SHOWN: readonly ViewType[] = [
  "table",
  "list",
  "board",
  "gallery",
  "calendar",
  "record",
  "chart",
];

/** A view other than the table, with the rows of the view and its shown columns. */
function OtherView({
  view,
  rows,
  columns,
  values,
  ...rest
}: Omit<ViewProps, "rows" | "visible" | "values"> & {
  rows: readonly PageRecord[];
  values: RowValues;
}) {
  const members = useMembers();
  const titles = usePageTitles();
  // Rows added here stay shown even when the filters of the view would hide them.
  const [added, setAdded] = useState<ReadonlySet<string>>(new Set());
  // Until the view or its filters change: then they apply to every row.
  const filterKey = `${view.id}:${JSON.stringify(view.filters)}`;
  // biome-ignore lint/correctness/useExhaustiveDependencies: reset when the filters change.
  useEffect(() => setAdded(new Set()), [filterKey]);
  const moment = useMoment();
  // biome-ignore lint/correctness/useExhaustiveDependencies: `moment` is what `today()` and `now()` read.
  const read = useMemo(() => {
    const byId = new Map(rows.map((row) => [row.id, row]));
    return columns.reader(
      (id) => values.get(id),
      (id) => byId.get(id),
      { names: members.name, titles },
    );
  }, [columns, values, rows, members.name, titles, moment]);
  const shownRows = useMemo(
    () => applyView(rows, read, columns, view, added, (id) => titles(id) || members.name(id)),
    [rows, read, columns, view, added, members, titles],
  );
  const hidden = new Set(view.hidden);
  const props: ViewProps = {
    ...rest,
    view,
    columns,
    rows: shownRows,
    values: read,
    visible: orderColumns(columns.properties, view.columns).filter((p) => !hidden.has(p.id)),
    onRowAdded: (id) => setAdded((prev) => new Set([...prev, id])),
  };
  switch (view.type) {
    case "list":
      return <ListView {...props} />;
    case "board":
      return <BoardView {...props} />;
    case "gallery":
      return <GalleryView {...props} />;
    case "calendar":
      return <CalendarView {...props} />;
    case "record":
      // A fresh position for each view.
      return <RecordView key={view.id} {...props} />;
    case "chart":
      return <ChartView {...props} />;
    default:
      return null;
  }
}

const LAST_VIEW = "trameo.database.view.";

/** The view last opened on this device for a database. */
function readLastView(databaseId: string): string | null {
  try {
    return window.localStorage.getItem(LAST_VIEW + databaseId);
  } catch {
    return null;
  }
}

function rememberView(databaseId: string, viewId: string) {
  try {
    window.localStorage.setItem(LAST_VIEW + databaseId, viewId);
  } catch {
    // Private mode: the first view opens next time.
  }
}

type RowValues = ReadonlyMap<string, Readonly<Record<string, unknown>>>;
const NO_ROWS: RowValues = new Map();

/** Row values of a database document, updated as they change. */
export function useRowValues(db: Y.Doc | null): RowValues {
  const store = useMemo(() => {
    const read = (): RowValues => {
      if (!db) return NO_ROWS;
      const values = new Map<string, Record<string, unknown>>();
      pagesOf(db).forEach((entry, id) => {
        if (entry instanceof Y.Map) values.set(id, rawValues(entry));
      });
      return values;
    };
    let snapshot = read();
    return {
      subscribe(onChange: () => void) {
        if (!db) return () => {};
        const rows = pagesOf(db);
        const refresh = () => {
          snapshot = read();
          onChange();
        };
        rows.observeDeep(refresh);
        refresh();
        return () => rows.unobserveDeep(refresh);
      },
      get: () => snapshot,
    };
  }, [db]);
  return useSyncExternalStore(store.subscribe, store.get);
}

/** Title of a row, edited in its cell (each keystroke is a minimal change of the Y.Text). */
function RowTitle({
  root,
  row,
  editable,
  autoFocus,
  onEnter,
}: {
  root: Y.Doc;
  row: PageRecord;
  editable: boolean;
  autoFocus: boolean;
  onEnter: () => void;
}) {
  const [value, setValue] = useState(row.title);
  const focused = useRef(false);
  useEffect(() => {
    if (!focused.current) setValue(row.title);
  }, [row.title]);
  if (!editable) {
    return (
      <span className={cn("min-w-0 flex-1 truncate px-1.5", !row.title.trim() && "text-fg-faint")}>
        {pageLabel(row.title)}
      </span>
    );
  }
  return (
    <input
      // biome-ignore lint/a11y/noAutofocus: a new row is named right away
      autoFocus={autoFocus}
      aria-label={t("Row name")}
      value={value}
      placeholder={t("Untitled")}
      onFocus={() => {
        focused.current = true;
      }}
      onBlur={() => {
        focused.current = false;
      }}
      onChange={(event) => {
        setValue(event.target.value);
        const text = titleText(root, row.id);
        if (text) replaceText(text, event.target.value);
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          onEnter();
        }
      }}
      className="h-7 w-full min-w-0 rounded-md border border-transparent bg-transparent px-1.5 font-medium outline-none placeholder:font-normal placeholder:text-fg-faint hover:bg-bg-hover focus:border-accent focus:bg-bg"
    />
  );
}

/**
 * Move to the trash and Open for a row of the table (#193), over the end of its first cell:
 * they take no room from the title. Open fills the zone at the end of the cell that shows
 * them on hover, and gives it its width: wherever the pointer comes in, it is over Open,
 * never over Move to the trash, which appears beside the zone (#1012). Keyboard focus shows
 * them too; on touch screens a handle opens them as a menu.
 */
export function RowActions({
  name,
  onOpen,
  onTrash,
}: {
  name: string;
  onOpen: () => void;
  onTrash: (() => void) | null;
}) {
  const shown =
    "opacity-0 transition-opacity group-focus-within/actions:opacity-100 group-hover/actions:opacity-100";
  return (
    <>
      <div
        data-row-actions
        className="group/actions absolute inset-y-0 right-0 [@media(hover:none)]:hidden"
      >
        {onTrash && (
          <button
            type="button"
            aria-label={t("Move {{name}} to the trash", { name })}
            title={t("Move to the trash")}
            onClick={onTrash}
            className={cn(
              "group/trash pointer-events-none absolute inset-y-0 right-full flex items-center group-focus-within/actions:pointer-events-auto group-hover/actions:pointer-events-auto",
              shown,
            )}
          >
            <span className="flex h-7 items-center rounded-l-md border border-r-0 border-border bg-bg pl-0.5 shadow-sm">
              <span className="grid size-6 shrink-0 place-items-center rounded text-fg-faint group-hover/trash:bg-bg-hover group-hover/trash:text-fg">
                <Trash2 className="size-3.5" />
              </span>
            </span>
          </button>
        )}
        <button
          type="button"
          aria-label={t("Open {{name}}", { name })}
          title={t("Open as page")}
          onClick={onOpen}
          className={cn("group/open flex h-full items-center pr-1", shown)}
        >
          <span
            className={cn(
              "flex h-7 items-center rounded-r-md border border-border bg-bg px-0.5 shadow-sm",
              onTrash ? "border-l-0" : "rounded-l-md",
            )}
          >
            <span className="flex h-6 shrink-0 items-center gap-1 whitespace-nowrap rounded px-1.5 text-[11px] font-medium text-fg-muted group-hover/open:bg-bg-hover group-hover/open:text-fg">
              <Maximize2 className="size-3" />
              {t("Open")}
            </span>
          </span>
        </button>
      </div>
      <div className="absolute inset-y-0 right-1 hidden items-center [@media(hover:none)]:flex">
        <Menu>
          <MenuTrigger asChild>
            <button
              type="button"
              aria-label={t("Actions on {{name}}", { name })}
              className="grid size-6 place-items-center rounded-md border border-border bg-bg text-fg-muted shadow-sm"
            >
              <MoreHorizontal className="size-3.5" />
            </button>
          </MenuTrigger>
          <MenuContent align="end">
            <MenuItem icon={Maximize2} onSelect={onOpen}>
              {t("Open as page")}
            </MenuItem>
            {onTrash && (
              <MenuItem icon={Trash2} danger onSelect={onTrash}>
                {t("Move to the trash")}
              </MenuItem>
            )}
          </MenuContent>
        </Menu>
      </div>
    </>
  );
}

const TITLE_WIDTH = 280;
const COLUMN_WIDTH = 200;

/** Drag handle on the right edge of a header: the new width is saved on release. */
function ResizeHandle({
  label,
  width,
  onResize,
  onDone,
}: {
  label: string;
  width: number;
  onResize: (width: number) => void;
  onDone: (width: number) => void;
}) {
  const start = useRef<{ x: number; width: number } | null>(null);
  const last = useRef(width);
  return (
    <div
      aria-hidden
      title={t("Width of {{name}}", { name: label })}
      data-resize={label}
      className="absolute top-0 -right-1 z-10 h-full w-2 cursor-col-resize touch-none hover:bg-accent/40"
      onPointerDown={(event) => {
        event.preventDefault();
        event.currentTarget.setPointerCapture(event.pointerId);
        start.current = { x: event.clientX, width };
        last.current = width;
      }}
      onPointerMove={(event) => {
        if (!start.current) return;
        last.current = Math.max(MIN_WIDTH, start.current.width + event.clientX - start.current.x);
        onResize(last.current);
      }}
      onPointerUp={() => {
        if (!start.current) return;
        start.current = null;
        onDone(last.current);
      }}
    />
  );
}

function DatabaseTable({
  root,
  db,
  databaseId,
  rows: allRows,
  columns: allColumns,
  values,
  view,
  editable,
  viewDoc = db,
  viewEditable = editable,
}: {
  root: Y.Doc;
  db: Y.Doc;
  databaseId: string;
  rows: readonly PageRecord[];
  columns: PropertySnapshot;
  values: RowValues;
  view: ViewRecord;
  editable: boolean;
  /** Where the view is kept (#439); the database by default. */
  viewDoc?: Y.Doc;
  viewEditable?: boolean;
}) {
  const members = useMembers();
  const titles = usePageTitles();
  const [focusRow, setFocusRow] = useState<string | null>(null);
  // Rows added here stay shown even when the filters of the view would hide them.
  const [added, setAdded] = useState<ReadonlySet<string>>(new Set());
  // Until the filters change: then they apply to every row.
  const filterKey = `${view.id}:${JSON.stringify(view.filters)}`;
  // biome-ignore lint/correctness/useExhaustiveDependencies: reset when the filters change.
  useEffect(() => setAdded(new Set()), [filterKey]);
  // Rows selected to move or trash together (#17).
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const [moving, setMoving] = useState(false);
  const addRow = (templateId?: string | null) => {
    const id = newRow(root, db, databaseId, templateId);
    setAdded((prev) => new Set([...prev, id]));
    setFocusRow(id);
  };
  const shown = useMemo(() => new Set(allColumns.properties.map((p) => p.id)), [allColumns]);
  const workspaceProperties = useProperties(root);
  const offered = workspaceProperties.properties.filter((p) => !shown.has(p.id));
  const hidden = new Set(view.hidden);
  // All the columns in the order of the view, the hidden ones too: a move keeps their place.
  const ordered = orderColumns(allColumns.properties, view.columns).map((p) => p.id);
  const visible = orderColumns(allColumns.properties, view.columns).filter(
    (p) => !hidden.has(p.id),
  );
  /** Puts `column` right before (or after) `target` in the order of the view. */
  const place = (column: string, target: string, after: boolean) => {
    if (column === target) return;
    const rest = ordered.filter((id) => id !== column);
    const at = rest.indexOf(target);
    if (at < 0) return;
    moveColumn(viewDoc, view.id, ordered, column, after ? at + 1 : at);
  };
  // Column being dragged by its header, and where it would land.
  const [draggedColumn, setDraggedColumn] = useState<string | null>(null);
  const [dropAt, setDropAt] = useState<{ column: string; after: boolean } | null>(null);
  const moment = useMoment();
  // biome-ignore lint/correctness/useExhaustiveDependencies: `moment` is what `today()` and `now()` read.
  const valuesOf = useMemo(() => {
    const byId = new Map(allRows.map((row) => [row.id, row]));
    return allColumns.reader(
      (id) => values.get(id),
      (id) => byId.get(id),
      { names: members.name, titles },
    );
  }, [allRows, allColumns, values, members.name, titles, moment]);
  const rows = useMemo(
    () =>
      applyView(allRows, valuesOf, allColumns, view, added, (id) => titles(id) || members.name(id)),
    [allRows, allColumns, valuesOf, view, added, members, titles],
  );
  // Width being dragged (shown at once, saved on release).
  const [dragging, setDragging] = useState<{ column: string; width: number } | null>(null);
  const widthOf = (column: string) =>
    dragging?.column === column
      ? dragging.width
      : (view.widths[column] ?? (column === TITLE_COLUMN ? TITLE_WIDTH : COLUMN_WIDTH));
  const sized = (column: string) => {
    const width = widthOf(column);
    return { width, minWidth: width, maxWidth: width };
  };
  const handle = (column: string, label: string) =>
    viewEditable ? (
      <ResizeHandle
        label={label}
        width={widthOf(column)}
        onResize={(width) => setDragging({ column, width })}
        onDone={(width) => {
          setColumnWidth(viewDoc, view.id, column, width);
          setDragging(null);
        }}
      />
    ) : null;

  const selection = rows.filter((row) => picked.has(row.id)).map((row) => row.id);
  const pick = (id: string, on: boolean) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const allPicked = rows.length > 0 && selection.length === rows.length;

  return (
    <div className="overflow-x-auto pb-2">
      {editable && selection.length > 0 && (
        <div
          role="toolbar"
          aria-label={t("Selected rows")}
          className="sticky left-0 mb-1 flex w-fit items-center gap-1 rounded-md bg-accent-subtle px-2 py-1 text-[12px] text-fg"
        >
          <span className="mr-2">
            {selection.length === 1
              ? t("1 row selected")
              : t("{{count}} rows selected", { count: selection.length })}
          </span>
          <button
            type="button"
            className="rounded px-1.5 py-0.5 hover:bg-bg-hover"
            onClick={() => setMoving(true)}
          >
            {t("Move…")}
          </button>
          <button
            type="button"
            className="rounded px-1.5 py-0.5 text-danger hover:bg-bg-hover"
            onClick={() => {
              deleteItems(root, selection);
              setPicked(new Set());
            }}
          >
            {t("Trash")}
          </button>
          <button
            type="button"
            aria-label={t("Cancel the selection")}
            className="grid size-5 place-items-center rounded hover:bg-bg-hover"
            onClick={() => setPicked(new Set())}
          >
            <X className="size-3.5" />
          </button>
        </div>
      )}
      <MoveToDialog
        root={root}
        pageIds={selection}
        open={moving}
        onOpenChange={setMoving}
        onMoved={(n) => n > 0 && setPicked(new Set())}
      />
      <table
        className="group/table w-max min-w-full border-collapse text-[13px]"
        aria-label={t("Rows")}
      >
        <thead>
          <tr className="border-b border-border text-left text-fg-muted">
            <th scope="col" style={sized(TITLE_COLUMN)} className="relative px-1 py-1 font-normal">
              <span className="flex h-7 items-center gap-1.5 px-1.5">
                {editable && rows.length > 0 && (
                  <input
                    type="checkbox"
                    aria-label={t("Select all rows")}
                    checked={allPicked}
                    ref={(input) => {
                      if (input) input.indeterminate = selection.length > 0 && !allPicked;
                    }}
                    onChange={(event) =>
                      setPicked(event.target.checked ? new Set(rows.map((r) => r.id)) : new Set())
                    }
                    className={cn(
                      "size-3.5 shrink-0 opacity-0 transition-opacity group-hover/table:opacity-100 focus-visible:opacity-100 [@media(hover:none)]:opacity-100",
                      selection.length > 0 && "opacity-100",
                    )}
                  />
                )}
                <FileText className="size-3.5 text-fg-faint" />
                {t("Name")}
              </span>
              {handle(TITLE_COLUMN, t("Name"))}
            </th>
            {visible.map((property, index) => (
              <th
                key={property.id}
                scope="col"
                data-column={property.name}
                style={sized(property.id)}
                draggable={viewEditable}
                onDragStart={(event) => {
                  event.dataTransfer.effectAllowed = "move";
                  event.dataTransfer.setData(COLUMN_DRAG, property.id);
                  setDraggedColumn(property.id);
                }}
                onDragOver={(event) => {
                  if (!draggedColumn || !event.dataTransfer.types.includes(COLUMN_DRAG)) return;
                  event.preventDefault();
                  event.dataTransfer.dropEffect = "move";
                  const box = event.currentTarget.getBoundingClientRect();
                  const after = event.clientX > box.left + box.width / 2;
                  if (dropAt?.column !== property.id || dropAt.after !== after) {
                    setDropAt({ column: property.id, after });
                  }
                }}
                onDragLeave={(event) => {
                  if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                    setDropAt((prev) => (prev?.column === property.id ? null : prev));
                  }
                }}
                onDrop={(event) => {
                  const column = event.dataTransfer.getData(COLUMN_DRAG);
                  event.preventDefault();
                  if (column && dropAt) place(column, property.id, dropAt.after);
                  setDropAt(null);
                  setDraggedColumn(null);
                }}
                onDragEnd={() => {
                  setDropAt(null);
                  setDraggedColumn(null);
                }}
                className={cn(
                  "relative border-l border-border px-1 py-1 font-normal",
                  draggedColumn === property.id && "opacity-50",
                  dropAt?.column === property.id &&
                    (dropAt.after
                      ? "shadow-[inset_-2px_0_0_var(--tr-accent)]"
                      : "shadow-[inset_2px_0_0_var(--tr-accent)]"),
                )}
              >
                <PropertyName
                  doc={db}
                  property={property}
                  editable={editable}
                  databaseId={databaseId}
                  column
                  onHideColumn={() =>
                    setViewHidden(viewDoc, view.id, [...view.hidden, property.id])
                  }
                  onMoveColumn={{
                    left:
                      index > 0
                        ? () => place(property.id, visible[index - 1]?.id ?? "", false)
                        : null,
                    right:
                      index < visible.length - 1
                        ? () => place(property.id, visible[index + 1]?.id ?? "", true)
                        : null,
                  }}
                />
                {handle(property.id, property.name)}
              </th>
            ))}
            {editable && (
              <th
                scope="col"
                className="min-w-[170px] border-l border-border px-1 py-1 font-normal whitespace-nowrap"
              >
                <AddProperty
                  doc={db}
                  properties={allColumns}
                  shown={shown}
                  onAdd={() => {}}
                  label={t("Add a column")}
                  create={createColumn}
                  rollups
                  workspace={{
                    properties: offered,
                    onPick: (id) => copyDefinition(root, db, id, "always"),
                  }}
                />
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const rowValues = valuesOf(row.id);
            return (
              <tr
                key={row.id}
                data-row={pageLabel(row.title)}
                className={cn(
                  "group/row border-b border-border hover:bg-bg-subtle",
                  picked.has(row.id) && "bg-accent-subtle hover:bg-accent-subtle",
                )}
              >
                <td className="relative px-1 py-0.5">
                  <div className="flex items-center gap-1">
                    {editable && (
                      <input
                        type="checkbox"
                        aria-label={t("Select {{name}}", { name: pageLabel(row.title) })}
                        checked={picked.has(row.id)}
                        onChange={(event) => pick(row.id, event.target.checked)}
                        className={cn(
                          "ml-1.5 size-3.5 shrink-0 opacity-0 transition-opacity group-hover/row:opacity-100 focus-visible:opacity-100 [@media(hover:none)]:opacity-100",
                          (selection.length > 0 || picked.has(row.id)) && "opacity-100",
                        )}
                      />
                    )}
                    {row.icon && (
                      <span className="shrink-0 pl-1 text-[15px] leading-none">
                        <IconGlyph icon={row.icon} size={15} />
                      </span>
                    )}
                    <RowTitle
                      root={root}
                      row={row}
                      editable={editable}
                      autoFocus={focusRow === row.id}
                      onEnter={() => addRow()}
                    />
                  </div>
                  <RowActions
                    name={pageLabel(row.title)}
                    onOpen={() => navigateToPage(row.id)}
                    onTrash={editable ? () => deleteItems(root, [row.id]) : null}
                  />
                </td>
                {visible.map((property) => (
                  <td
                    key={property.id}
                    // A required value can still be missing (offline device, import, API): flagged.
                    data-missing={property.required && !rowValues.has(property.id) ? "" : undefined}
                    title={
                      property.required && !rowValues.has(property.id)
                        ? t("Required value missing")
                        : undefined
                    }
                    className="border-l border-border px-1 py-0.5 align-top data-[missing]:bg-danger/5 data-[missing]:shadow-[inset_0_0_0_1px_var(--color-danger)]"
                  >
                    <ValueEditor
                      doc={db}
                      property={property}
                      value={rowValues.get(property.id)}
                      error={formulaErrorOf(rowValues, property.id)}
                      editable={editable}
                      onChange={(value) => {
                        ensureRow(db, row.id);
                        setPropertyValue(db, row.id, property.id, value);
                      }}
                      pageId={row.id}
                    />
                  </td>
                ))}
                {editable && <td className="border-l border-border" />}
              </tr>
            );
          })}
        </tbody>
      </table>
      {rows.length === 0 && (
        <p className="px-2 py-3 text-fg-faint">
          {allRows.length === 0 ? t("No rows yet.") : t("No row matches the filters of this view.")}
        </p>
      )}
      {editable && (
        <div className="mt-1 flex items-center">
          <button
            type="button"
            onClick={() => addRow()}
            className="flex h-8 items-center gap-1.5 rounded-md px-2 text-[13px] text-fg-faint hover:bg-bg-hover hover:text-fg"
          >
            <Plus className="size-3.5" />
            {t("New row")}
          </button>
          <RowTemplatesMenu
            root={root}
            db={db}
            databaseId={databaseId}
            onRow={(id) => {
              setAdded((prev) => new Set([...prev, id]));
              setFocusRow(id);
            }}
          />
        </div>
      )}
    </div>
  );
}

/** Views of a database: tabs, settings and the view shown (its page, or a block). */
function DatabaseBody({
  databaseId,
  database,
  viewId,
  onViewChange,
  editable,
  files,
  blockViews = null,
  viewEditable,
}: {
  databaseId: string;
  database: ReturnType<typeof useDocument>;
  viewId: string | null;
  onViewChange: (id: string) => void;
  editable: boolean;
  files: FileHost | null;
  /** The block's own views (#439), in place of the database's. */
  blockViews?: Y.Doc | null;
  /** Whether the views can be changed; by default, like the data. */
  viewEditable?: boolean | undefined;
}) {
  const { doc: root, tree } = useWorkspace();
  const db = database.document?.doc ?? null;
  // Reverse relations (ADR 0054) join the stored columns and values.
  const { columns, values } = useReverseColumns(databaseId, useProperties(db), useRowValues(db));
  const viewDoc = blockViews ?? db;
  const views = useViews(viewDoc);
  const view = views.find((v) => v.id === viewId) ?? views[0] ?? null;
  if (!root || !db || !viewDoc || !database.loaded || !view) {
    return <p className="text-fg-faint">{t("Loading…")}</p>;
  }
  const rows = databaseRows(tree, databaseId);
  const canEdit = editable && database.denied === null;
  const canChangeViews = viewEditable ?? canEdit;
  return (
    <>
      <DatabaseViewBar
        db={viewDoc}
        views={views}
        view={view}
        columns={columns}
        editable={canChangeViews}
        types={VIEW_TYPES_SHOWN}
        onSelect={onViewChange}
      />
      <ViewBoundary resetKey={view}>
        {view.type === "table" ? (
          <DatabaseTable
            root={root}
            db={db}
            databaseId={databaseId}
            rows={rows}
            columns={columns}
            values={values}
            view={view}
            editable={canEdit}
            viewDoc={viewDoc}
            viewEditable={canChangeViews}
          />
        ) : (
          <OtherView
            root={root}
            db={db}
            databaseId={databaseId}
            rows={rows}
            columns={columns}
            values={values}
            view={view}
            editable={canEdit}
            files={files}
            viewDoc={viewDoc}
            viewEditable={canChangeViews}
          />
        )}
      </ViewBoundary>
    </>
  );
}

/** A database shown inside a page (block "databaseView"): its title, then its views. */
function DatabaseEmbed({
  databaseId,
  viewId,
  editable,
  onViewChange,
  ownViews,
  views,
  pageDoc,
  blockId,
  onBlockChange,
}: DatabaseEmbedProps) {
  const workspace = useWorkspace();
  const { tree, canWrite } = workspace;
  const record = tree.get(databaseId);
  const database = useDocument(record ? databaseId : null);
  const db = database.loaded ? (database.document?.doc ?? null) : null;
  const canChangePage = canWrite && editable && !tree.isInTrash(databaseId);
  // Views of the block itself (#439), kept in the page (#451).
  const { doc: blockViews, hasViews } = useBlockViews({
    own: ownViews,
    views,
    pageDoc,
    blockId,
    canWrite: canChangePage,
    onSnapshot: (next) => onBlockChange({ views: next }),
  });
  // A block with views of its own but none yet starts with the first view of the database.
  useEffect(() => {
    if (ownViews && !hasViews && db && canChangePage) {
      onBlockChange({ views: startingViews(db) });
    }
  }, [ownViews, hasViews, db, canChangePage, onBlockChange]);
  // In a read-only page, another view can still be looked at (not saved).
  const [localView, setLocalView] = useState<string | null>(null);
  const instance = useInstance();
  const files = useFileHost(
    workspace.info?.id ?? null,
    canWrite && editable,
    instance.data?.max_upload_bytes ?? null,
  );
  if (!record) return null;
  return (
    <div className="flex flex-col" data-database-embed={pageLabel(record.title)}>
      <div className="mb-1 flex items-center gap-1">
        <button
          type="button"
          onClick={() => navigateToPage(databaseId)}
          className="flex w-fit items-center gap-1.5 rounded-md px-1 py-0.5 text-[16px] font-semibold hover:bg-bg-hover"
        >
          {record.icon ? (
            <IconGlyph icon={record.icon} size={18} />
          ) : (
            <Table2 className="size-4 text-fg-faint" />
          )}
          {pageLabel(record.title)}
        </button>
        {canChangePage && (
          <BlockViewsMenu
            own={ownViews}
            db={db}
            blockViews={blockViews}
            viewId={viewId}
            canSaveToDatabase={database.denied === null}
            onChange={onBlockChange}
            onViewChange={onViewChange}
          />
        )}
      </div>
      <DatabaseBody
        databaseId={databaseId}
        database={database}
        viewId={editable ? viewId : (localView ?? viewId)}
        onViewChange={(id) => (editable ? onViewChange(id) : setLocalView(id))}
        editable={canChangePage}
        files={files}
        blockViews={blockViews}
        viewEditable={blockViews ? canChangePage : undefined}
      />
    </div>
  );
}

/** The databases of the workspace, for the editor of a page (#17, slice 5). */
export function useDatabaseHost(pageId: string, canCreate: boolean): DatabaseHost | null {
  const { doc: root, tree } = useWorkspace();
  const current = useRef(tree);
  current.current = tree;
  const create = useRef(canCreate);
  create.current = canCreate;
  return useMemo(() => {
    if (!root) return null;
    const refOf = (record: PageRecord) => ({
      id: record.id,
      title: pageLabel(record.title),
      icon: record.icon,
    });
    return {
      Embed: DatabaseEmbed,
      create: () => (create.current ? createDatabase(root, { parent: pageId }) : null),
      search(query, limit = 12) {
        const q = query.trim().toLowerCase();
        return [...current.current.pages.values()]
          .filter(
            (r) =>
              r.kind === "database" &&
              !current.current.isInTrash(r.id) &&
              pageLabel(r.title).toLowerCase().includes(q),
          )
          .slice(0, limit)
          .map(refOf);
      },
      get(id) {
        const record = current.current.get(id);
        return record && record.kind === "database" && !current.current.isInTrash(id)
          ? refOf(record)
          : null;
      },
    } satisfies DatabaseHost;
  }, [root, pageId]);
}

/** Type of the data dragged with a column header (#199). */
const COLUMN_DRAG = "application/x-trameo-column";

export function DatabaseView({
  databaseId,
  onExpand,
}: {
  databaseId: string;
  onExpand?: (() => void) | undefined;
}) {
  const workspace = useWorkspace();
  const { doc: root, tree, canWrite, synced } = workspace;
  const record = tree.get(databaseId);
  const database = useDocument(record ? databaseId : null);
  const db = database.document?.doc ?? null;
  const [viewId, setViewId] = useState<string | null>(() => readLastView(databaseId));
  const selectView = (id: string) => {
    setViewId(id);
    rememberView(databaseId, id);
  };
  const [focusTitle] = useState(() => wantsTitleFocus(databaseId));
  const instance = useInstance();
  const [offering, setOffering] = useState(false);
  const inTrash = tree.isInTrash(databaseId);
  const [exporting, setExporting] = useState(false);
  const [importing, setImporting] = useState(false);
  const editable = canWrite && !inTrash;
  const files = useFileHost(
    workspace.info?.id ?? null,
    editable,
    instance.data?.max_upload_bytes ?? null,
  );
  const label = record ? pageLabel(record.title) : "";

  useDocumentTitle(label);

  if (!record || !root) return null;
  const text = titleText(root, databaseId);
  const rows = databaseRows(tree, databaseId);
  const crumbs = [...tree.ancestors(databaseId), record].map((p) => ({
    id: p.id,
    label: pageLabel(p.title),
  }));

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={crumbs}
        synced={synced && database.synced}
        actions={
          <Menu>
            <MenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label={t("Database actions")}>
                <MoreHorizontal className="size-4" />
              </Button>
            </MenuTrigger>
            <MenuContent align="end">
              {editable && (
                <MenuItem
                  icon={Plus}
                  onSelect={() => db && navigateToPage(newRow(root, db, databaseId))}
                >
                  {t("New row as page")}
                </MenuItem>
              )}
              <MenuItem icon={Link} onSelect={() => void copyPageLink(databaseId)}>
                {t("Copy link")}
              </MenuItem>
              <MenuItem
                icon={FileSpreadsheet}
                onSelect={() => window.location.assign(`/api/v1/pages/${databaseId}/csv`)}
              >
                {t("Export as CSV")}
              </MenuItem>
              {editable && db && database.loaded && (
                <MenuItem icon={Import} onSelect={() => setImporting(true)}>
                  {t("Import a CSV file…")}
                </MenuItem>
              )}
              {!inTrash && workspace.info && (
                <MenuItem icon={FileCode} onSelect={() => setExporting(true)}>
                  {t("Export as HTML…")}
                </MenuItem>
              )}
              {editable && (
                <>
                  <MenuSeparator />
                  <PageWidthChoice doc={root} record={record} />
                  <MenuSeparator />
                  <AiAccessChoice doc={root} tree={tree} id={databaseId} />
                  <MenuItem icon={ListFilter} onSelect={() => setOffering(true)}>
                    {t("Rows offered in links…")}
                  </MenuItem>
                  <MenuItem icon={Copy} onSelect={() => void duplicateAndOpen(root, databaseId)}>
                    {rows.length > 0 ? t("Duplicate without rows") : t("Duplicate")}
                  </MenuItem>
                  {rows.length > 0 && (
                    <MenuItem
                      icon={CopyPlus}
                      onSelect={() => void duplicateAndOpen(root, databaseId, true)}
                    >
                      {t("Duplicate with rows")}
                    </MenuItem>
                  )}
                  <MenuItem icon={Trash2} danger onSelect={() => deleteItems(root, [databaseId])}>
                    {t("Move to the trash")}
                  </MenuItem>
                </>
              )}
            </MenuContent>
          </Menu>
        }
      />
      {importing && db && (
        <CsvImportDialog
          destination={{ id: databaseId, title: label, doc: db }}
          onClose={() => setImporting(false)}
        />
      )}
      {workspace.info && (
        <ExportDialog
          workspaceId={workspace.info.id}
          workspaceName={workspace.info.name}
          format="html"
          page={{ id: databaseId, title: label, choice: false }}
          open={exporting}
          onOpenChange={setExporting}
        />
      )}
      {offering && editable && db && (
        <RowsOfferedDialog root={root} record={record} db={db} onClose={() => setOffering(false)} />
      )}
      {!canWrite && (
        <div className="border-y border-border bg-bg-subtle px-4 py-1.5 text-center text-[12px] text-fg-muted">
          {t("Read only: your role in this workspace does not allow changing pages.")}
        </div>
      )}
      {inTrash && canWrite && (
        <TrashBanner
          id={databaseId}
          what={t("This database")}
          onRestore={() => restorePage(root, databaseId)}
          onPurge={() => {
            purgePage(root, databaseId);
            window.history.back();
          }}
        />
      )}
      <main data-tab-scroll className="flex-1 overflow-y-auto">
        {record.cover && (
          <CoverBanner
            doc={root}
            pageId={databaseId}
            cover={record.cover}
            files={files}
            editable={editable}
          />
        )}
        <div
          className={cn(
            "mx-auto px-6 pb-32 sm:px-12",
            widthClass[record.width],
            record.cover ? (record.icon ? "pt-0" : "pt-8") : "pt-16",
          )}
        >
          <IconHeader
            icon={record.icon}
            editable={editable}
            onChange={(icon) => setIcon(root, databaseId, icon)}
            fallback={<Table2 className="size-12" strokeWidth={1.5} />}
            label={label}
            overlap={record.cover !== null}
            actions={
              !record.cover && editable ? (
                <AddCoverButton doc={root} pageId={databaseId} files={files} />
              ) : undefined
            }
          />
          {text && (
            <TitleInput
              text={text}
              autoFocus={focusTitle && editable}
              onFocused={() => titleFocused(databaseId)}
              readOnly={!editable}
              placeholder={t("Untitled database")}
              label={t("Database title")}
              onSubmit={() => {
                if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
              }}
            />
          )}
          <DescriptionInput
            value={record.description}
            editable={editable}
            onChange={(text) => setDescription(root, databaseId, text)}
          />
          <p className="mb-3 text-[13px] text-fg-muted">
            {t("Database ·")}{" "}
            {rows.length === 0 ? t("empty") : t("{{count}} rows", { count: rows.length })}
          </p>
          <DatabaseBody
            databaseId={databaseId}
            database={database}
            viewId={viewId}
            onViewChange={selectView}
            editable={editable}
            files={files}
          />
        </div>
      </main>
    </>
  );
}
