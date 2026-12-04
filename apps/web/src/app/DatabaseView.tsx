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
  createRow,
  databaseRows,
  ensureRow,
  MIN_WIDTH,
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
  TITLE_COLUMN,
  titleText,
  trashPage,
  type ViewRecord,
  type ViewType,
} from "@trameo/workspace";
import {
  FileSpreadsheet,
  FileText,
  Maximize2,
  MoreHorizontal,
  Plus,
  Table2,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import * as Y from "yjs";
import { useInstance } from "./api.ts";
import { DatabaseViewBar, useViews } from "./DatabaseViewBar.tsx";
import {
  BoardView,
  CalendarView,
  GalleryView,
  ListView,
  type ViewProps,
} from "./DatabaseViews.tsx";
import { useFileHost } from "./files.ts";
import { Header } from "./Header.tsx";
import { MoveToDialog } from "./moves.tsx";
import { navigateToPage } from "./navigation.ts";
import { AddCoverButton, CoverBanner } from "./PageCover.tsx";
import { IconHeader } from "./PageIcon.tsx";
import { useMembers } from "./people.ts";
import { AddProperty, PropertyName, ValueEditor } from "./properties.tsx";
import { useDocument } from "./sync.ts";
import { TitleInput } from "./TitleInput.tsx";
import { TrashBanner } from "./TrashBanner.tsx";
import { consumeTitleFocus } from "./ui-state.ts";
import { pageLabel, useProperties, useWorkspace } from "./workspace.tsx";

/** View types this version shows (the others come with slice 4). */
const VIEW_TYPES_SHOWN: readonly ViewType[] = ["table", "list", "board", "gallery", "calendar"];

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
  const read = useMemo(() => {
    const cache = new Map<string, ReturnType<PropertySnapshot["values"]>>();
    const byId = new Map(rows.map((row) => [row.id, row]));
    return (id: string) => {
      let found = cache.get(id);
      if (!found) {
        found = columns.values(values.get(id) ?? {}, byId.get(id));
        cache.set(id, found);
      }
      return found;
    };
  }, [columns, values, rows]);
  const shownRows = useMemo(
    () => applyView(rows, read, columns, view, undefined, members.name),
    [rows, read, columns, view, members],
  );
  const hidden = new Set(view.hidden);
  const props: ViewProps = {
    ...rest,
    view,
    columns,
    rows: shownRows,
    values: read,
    visible: columns.properties.filter((p) => !hidden.has(p.id)),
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

/** Description under the title: saved when leaving the field (Enter or a click away). */
function DescriptionInput({
  value,
  editable,
  onChange,
}: {
  value: string;
  editable: boolean;
  onChange: (text: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  const focused = useRef(false);
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (!focused.current) setDraft(value);
  }, [value]);
  // Grows with its text.
  // biome-ignore lint/correctness/useExhaustiveDependencies: measured again for each text.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [draft]);
  if (!editable) {
    return value ? (
      <p className="mb-2 whitespace-pre-wrap text-[14px] text-fg-muted">{value}</p>
    ) : null;
  }
  return (
    <textarea
      ref={ref}
      rows={1}
      value={draft}
      aria-label="Description de la base"
      placeholder="Ajouter une description…"
      onFocus={() => {
        focused.current = true;
      }}
      onChange={(event) => setDraft(event.target.value)}
      onBlur={() => {
        focused.current = false;
        if (draft !== value) onChange(draft);
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter" && !event.shiftKey) {
          event.preventDefault();
          event.currentTarget.blur();
        }
        if (event.key === "Escape") {
          setDraft(value);
          event.currentTarget.blur();
        }
      }}
      className="-mx-1 mb-2 block w-full resize-none overflow-hidden rounded-md border border-transparent bg-transparent px-1 py-0.5 text-[14px] text-fg-muted outline-none placeholder:text-fg-faint placeholder:opacity-0 hover:placeholder:opacity-100 focus:border-accent focus:placeholder:opacity-100"
    />
  );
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
      <span className={cn("truncate px-1.5", !row.title.trim() && "text-fg-faint")}>
        {pageLabel(row.title)}
      </span>
    );
  }
  return (
    <input
      // biome-ignore lint/a11y/noAutofocus: a new row is named right away
      autoFocus={autoFocus}
      aria-label="Nom de la ligne"
      value={value}
      placeholder="Sans titre"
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
      title={`Largeur de ${label}`}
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
}: {
  root: Y.Doc;
  db: Y.Doc;
  databaseId: string;
  rows: readonly PageRecord[];
  columns: PropertySnapshot;
  values: RowValues;
  view: ViewRecord;
  editable: boolean;
}) {
  const members = useMembers();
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
  const addRow = () => {
    const id = createRow(root, db, databaseId);
    setAdded((prev) => new Set([...prev, id]));
    setFocusRow(id);
  };
  const shown = useMemo(() => new Set(allColumns.properties.map((p) => p.id)), [allColumns]);
  const workspaceProperties = useProperties(root);
  const offered = workspaceProperties.properties.filter((p) => !shown.has(p.id));
  const hidden = new Set(view.hidden);
  const visible = allColumns.properties.filter((p) => !hidden.has(p.id));
  const rows = useMemo(() => {
    const byId = new Map(allRows.map((row) => [row.id, row]));
    return applyView(
      allRows,
      (id) => allColumns.values(values.get(id) ?? {}, byId.get(id)),
      allColumns,
      view,
      added,
      members.name,
    );
  }, [allRows, allColumns, values, view, added, members]);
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
    editable ? (
      <ResizeHandle
        label={label}
        width={widthOf(column)}
        onResize={(width) => setDragging({ column, width })}
        onDone={(width) => {
          setColumnWidth(db, view.id, column, width);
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
          aria-label="Lignes sélectionnées"
          className="sticky left-0 mb-1 flex w-fit items-center gap-1 rounded-md bg-accent-subtle px-2 py-1 text-[12px] text-fg"
        >
          <span className="mr-2">
            {selection.length === 1
              ? "1 ligne sélectionnée"
              : `${selection.length} lignes sélectionnées`}
          </span>
          <button
            type="button"
            className="rounded px-1.5 py-0.5 hover:bg-bg-hover"
            onClick={() => setMoving(true)}
          >
            Déplacer…
          </button>
          <button
            type="button"
            className="rounded px-1.5 py-0.5 text-danger hover:bg-bg-hover"
            onClick={() => {
              root.transact(() => {
                for (const id of selection) trashPage(root, id);
              });
              setPicked(new Set());
            }}
          >
            Corbeille
          </button>
          <button
            type="button"
            aria-label="Annuler la sélection"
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
        aria-label="Lignes"
      >
        <thead>
          <tr className="border-b border-border text-left text-fg-muted">
            <th scope="col" style={sized(TITLE_COLUMN)} className="relative px-1 py-1 font-normal">
              <span className="flex h-7 items-center gap-1.5 px-1.5">
                {editable && rows.length > 0 && (
                  <input
                    type="checkbox"
                    aria-label="Sélectionner toutes les lignes"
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
                Nom
              </span>
              {handle(TITLE_COLUMN, "Nom")}
            </th>
            {visible.map((property) => (
              <th
                key={property.id}
                scope="col"
                data-column={property.name}
                style={sized(property.id)}
                className="relative border-l border-border px-1 py-1 font-normal"
              >
                <PropertyName
                  doc={db}
                  property={property}
                  editable={editable}
                  onHide={() => {}}
                  column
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
                  label="Ajouter une colonne"
                  create={createColumn}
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
            const rowValues = allColumns.values(values.get(row.id) ?? {}, row);
            return (
              <tr
                key={row.id}
                data-row={pageLabel(row.title)}
                className={cn(
                  "group/row border-b border-border hover:bg-bg-subtle",
                  picked.has(row.id) && "bg-accent-subtle hover:bg-accent-subtle",
                )}
              >
                <td className="px-1 py-0.5">
                  <div className="flex items-center gap-1">
                    {editable && (
                      <input
                        type="checkbox"
                        aria-label={`Sélectionner ${pageLabel(row.title)}`}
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
                      onEnter={addRow}
                    />
                    <button
                      type="button"
                      aria-label={`Ouvrir ${pageLabel(row.title)}`}
                      title="Ouvrir en page"
                      onClick={() => navigateToPage(row.id)}
                      className="flex h-6 shrink-0 items-center gap-1 rounded border border-border bg-bg px-1.5 text-[11px] font-medium text-fg-muted opacity-0 transition-opacity group-hover/row:opacity-100 focus-visible:opacity-100 hover:text-fg [@media(hover:none)]:opacity-100"
                    >
                      <Maximize2 className="size-3" />
                      Ouvrir
                    </button>
                    {editable && (
                      <button
                        type="button"
                        aria-label={`Mettre ${pageLabel(row.title)} à la corbeille`}
                        title="Mettre à la corbeille"
                        onClick={() => trashPage(root, row.id)}
                        className="grid size-6 shrink-0 place-items-center rounded text-fg-faint opacity-0 transition-opacity group-hover/row:opacity-100 focus-visible:opacity-100 hover:bg-bg-hover hover:text-fg [@media(hover:none)]:opacity-100"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    )}
                  </div>
                </td>
                {visible.map((property) => (
                  <td
                    key={property.id}
                    // A required value can still be missing (offline device, import, API): flagged.
                    data-missing={property.required && !rowValues.has(property.id) ? "" : undefined}
                    title={
                      property.required && !rowValues.has(property.id)
                        ? "Valeur obligatoire manquante"
                        : undefined
                    }
                    className="border-l border-border px-1 py-0.5 align-top data-[missing]:bg-danger/5 data-[missing]:shadow-[inset_0_0_0_1px_var(--color-danger)]"
                  >
                    <ValueEditor
                      doc={db}
                      property={property}
                      value={rowValues.get(property.id)}
                      editable={editable}
                      onChange={(value) => {
                        ensureRow(db, row.id);
                        setPropertyValue(db, row.id, property.id, value);
                      }}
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
          {allRows.length === 0
            ? "Aucune ligne pour l'instant."
            : "Aucune ligne ne correspond aux filtres de cette vue."}
        </p>
      )}
      {editable && (
        <button
          type="button"
          onClick={addRow}
          className="mt-1 flex h-8 items-center gap-1.5 rounded-md px-2 text-[13px] text-fg-faint hover:bg-bg-hover hover:text-fg"
        >
          <Plus className="size-3.5" />
          Nouvelle ligne
        </button>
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
}: {
  databaseId: string;
  database: ReturnType<typeof useDocument>;
  viewId: string | null;
  onViewChange: (id: string) => void;
  editable: boolean;
  files: FileHost | null;
}) {
  const { doc: root, tree } = useWorkspace();
  const db = database.document?.doc ?? null;
  const columns = useProperties(db);
  const values = useRowValues(db);
  const views = useViews(db);
  const view = views.find((v) => v.id === viewId) ?? views[0] ?? null;
  if (!root || !db || !database.loaded || !view) {
    return <p className="text-fg-faint">Chargement…</p>;
  }
  const rows = databaseRows(tree, databaseId);
  const canEdit = editable && database.denied === null;
  return (
    <>
      <DatabaseViewBar
        db={db}
        views={views}
        view={view}
        columns={columns}
        editable={canEdit}
        types={VIEW_TYPES_SHOWN}
        onSelect={onViewChange}
      />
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
        />
      )}
    </>
  );
}

/** A database shown inside a page (block "databaseView"): its title, then its views. */
export function DatabaseEmbed({ databaseId, viewId, editable, onViewChange }: DatabaseEmbedProps) {
  const workspace = useWorkspace();
  const { tree, canWrite } = workspace;
  const record = tree.get(databaseId);
  const database = useDocument(record ? databaseId : null);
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
      <button
        type="button"
        onClick={() => navigateToPage(databaseId)}
        className="mb-1 flex w-fit items-center gap-1.5 rounded-md px-1 py-0.5 text-[16px] font-semibold hover:bg-bg-hover"
      >
        {record.icon ? (
          <IconGlyph icon={record.icon} size={18} />
        ) : (
          <Table2 className="size-4 text-fg-faint" />
        )}
        {pageLabel(record.title)}
      </button>
      <DatabaseBody
        databaseId={databaseId}
        database={database}
        viewId={editable ? viewId : (localView ?? viewId)}
        onViewChange={(id) => (editable ? onViewChange(id) : setLocalView(id))}
        editable={canWrite && editable && !tree.isInTrash(databaseId)}
        files={files}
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
  const [focusTitle] = useState(() => consumeTitleFocus(databaseId));
  const instance = useInstance();
  const inTrash = tree.isInTrash(databaseId);
  const editable = canWrite && !inTrash;
  const files = useFileHost(
    workspace.info?.id ?? null,
    editable,
    instance.data?.max_upload_bytes ?? null,
  );
  const label = record ? pageLabel(record.title) : "";

  useEffect(() => {
    document.title = `${label} · Trameo`;
  }, [label]);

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
              <Button variant="ghost" size="icon" aria-label="Actions sur la base">
                <MoreHorizontal className="size-4" />
              </Button>
            </MenuTrigger>
            <MenuContent align="end">
              {editable && (
                <MenuItem
                  icon={Plus}
                  onSelect={() => db && navigateToPage(createRow(root, db, databaseId))}
                >
                  Nouvelle ligne en page
                </MenuItem>
              )}
              <MenuItem
                icon={FileSpreadsheet}
                onSelect={() => window.location.assign(`/api/v1/pages/${databaseId}/csv`)}
              >
                Exporter en CSV
              </MenuItem>
              {editable && (
                <>
                  <MenuSeparator />
                  <MenuItem icon={Trash2} danger onSelect={() => trashPage(root, databaseId)}>
                    Mettre à la corbeille
                  </MenuItem>
                </>
              )}
            </MenuContent>
          </Menu>
        }
      />
      {!canWrite && (
        <div className="border-y border-border bg-bg-subtle px-4 py-1.5 text-center text-[12px] text-fg-muted">
          Lecture seule : votre rôle dans cet espace ne permet pas de modifier les pages.
        </div>
      )}
      {inTrash && canWrite && (
        <TrashBanner
          what="Cette base"
          onRestore={() => restorePage(root, databaseId)}
          onPurge={() => {
            purgePage(root, databaseId);
            window.history.back();
          }}
        />
      )}
      <main className="flex-1 overflow-y-auto">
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
            "mx-auto max-w-[1200px] px-6 pb-32 sm:px-12",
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
              readOnly={!editable}
              placeholder="Base sans titre"
              label="Titre de la base"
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
            Base de données ·{" "}
            {rows.length === 0 ? "vide" : `${rows.length} ligne${rows.length > 1 ? "s" : ""}`}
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
