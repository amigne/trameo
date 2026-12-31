/**
 * Views of a database (#17, slice 3): tabs to switch, add, rename, duplicate or delete a
 * view, and the settings of the current one (filters, sorts, shown columns).
 */
import {
  Button,
  cn,
  Menu,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuTrigger,
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@trameo/ui";
import {
  columnValueType,
  createView,
  deleteView,
  duplicateView,
  type FilterOp,
  moveColumn,
  orderColumns,
  type PropertyRecord,
  type PropertySnapshot,
  readViews,
  renameView,
  setViewFilters,
  setViewHidden,
  setViewSorts,
  TITLE_COLUMN,
  type ViewFilter,
  type ViewRecord,
  type ViewSort,
  type ViewType,
  viewsOf,
} from "@trameo/workspace";
import {
  ArrowDown,
  ArrowDownUp,
  ArrowUp,
  CalendarDays,
  ChartColumn,
  Columns3,
  Copy,
  Filter,
  GalleryVerticalEnd,
  IdCard,
  KanbanSquare,
  List,
  Pencil,
  Plus,
  Table2,
  Trash2,
  X,
} from "lucide-react";
import { type ComponentType, type ReactNode, useMemo, useState, useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { editedNumber, parseTyped } from "./number-text.ts";
import { useMembers } from "./people.ts";
import { useWorkspace } from "./workspace.tsx";

const VIEW_ICON: Record<ViewType, ComponentType<{ className?: string }>> = {
  table: Table2,
  list: List,
  board: KanbanSquare,
  gallery: GalleryVerticalEnd,
  calendar: CalendarDays,
  record: IdCard,
  chart: ChartColumn,
};

const VIEW_LABEL: Record<ViewType, string> = {
  get table() {
    return t("Table");
  },
  get list() {
    return t("List");
  },
  get board() {
    return t("Kanban");
  },
  get gallery() {
    return t("Gallery");
  },
  get calendar() {
    return t("Calendar");
  },
  get chart() {
    return t("Chart");
  },
  get record() {
    return t("Record");
  },
};

/** Views of a database document, updated as they change. */
export function useViews(db: Y.Doc | null): ViewRecord[] {
  const store = useMemo(() => {
    let snapshot = db ? readViews(db) : [];
    return {
      subscribe(onChange: () => void) {
        if (!db) return () => {};
        const views = viewsOf(db);
        const refresh = () => {
          snapshot = readViews(db);
          onChange();
        };
        views.observeDeep(refresh);
        refresh();
        return () => views.unobserveDeep(refresh);
      },
      get: () => snapshot,
    };
  }, [db]);
  return useSyncExternalStore(store.subscribe, store.get);
}

export interface ColumnChoice {
  readonly id: string;
  readonly name: string;
  readonly type: string;
}

/** Columns a view can filter or sort on: the title, then `extra`, then the properties. */
export function columnChoices(
  columns: PropertySnapshot,
  extra: readonly ColumnChoice[] = [],
): ColumnChoice[] {
  return [
    { id: TITLE_COLUMN, name: t("Name"), type: "text" },
    ...extra,
    // Computed columns filter as a date or a person (ADR 0022).
    ...columns.properties.map((p) => ({ id: p.id, name: p.name, type: columnValueType(p) })),
  ];
}

const OPS_BY_TYPE: Record<string, readonly FilterOp[]> = {
  text: ["contains", "notContains", "is", "isNot", "empty", "notEmpty"],
  url: ["contains", "notContains", "is", "isNot", "empty", "notEmpty"],
  email: ["contains", "notContains", "is", "isNot", "empty", "notEmpty"],
  number: ["is", "isNot", "gt", "lt", "gte", "lte", "empty", "notEmpty"],
  date: ["is", "before", "after", "empty", "notEmpty"],
  select: ["is", "isNot", "empty", "notEmpty"],
  multiSelect: ["contains", "notContains", "empty", "notEmpty"],
  checkbox: ["checked", "unchecked"],
  person: ["contains", "notContains", "empty", "notEmpty"],
  relation: ["contains", "notContains", "empty", "notEmpty"],
  files: ["empty", "notEmpty"],
  tags: ["contains", "notContains", "empty", "notEmpty"],
};

const OP_LABEL: Record<FilterOp, string> = {
  get contains() {
    return t("contains");
  },
  get notContains() {
    return t("does not contain");
  },
  get is() {
    return t("is");
  },
  get isNot() {
    return t("is not");
  },
  get empty() {
    return t("is empty");
  },
  get notEmpty() {
    return t("is not empty");
  },
  gt: ">",
  lt: "<",
  gte: "≥",
  lte: "≤",
  get before() {
    return t("before");
  },
  get after() {
    return t("after");
  },
  get checked() {
    return t("is checked");
  },
  get unchecked() {
    return t("is not checked");
  },
};

const NO_VALUE: readonly FilterOp[] = ["empty", "notEmpty", "checked", "unchecked"];

const selectClass =
  "h-7 min-w-0 rounded-md border border-border bg-bg px-1.5 text-[13px] outline-none focus:border-accent";

/**
 * One filter: column, condition, value. `extra` adds built-in columns (collections, ADR
 * 0020): type "tags" takes a tag among `tags`, type "date" a day.
 */
export function FilterRow({
  filter,
  columns,
  onChange,
  onRemove,
  extra = [],
  tags = [],
}: {
  filter: ViewFilter;
  columns: PropertySnapshot;
  onChange: (filter: ViewFilter) => void;
  onRemove: () => void;
  extra?: readonly ColumnChoice[];
  tags?: readonly { id: string; name: string }[];
}) {
  const choices = columnChoices(columns, extra);
  const members = useMembers();
  const { tree } = useWorkspace();
  const property: PropertyRecord | undefined = columns.get(filter.property);
  // The rows a relation links to; for a reverse relation, those of its source (ADR 0054).
  const relationRows = property?.relationTo ?? property?.reverseOf?.database ?? null;
  const builtIn = extra.find((c) => c.id === filter.property);
  const type =
    filter.property === TITLE_COLUMN
      ? "text"
      : (builtIn?.type ?? (property ? columnValueType(property) : "text"));
  const ops = OPS_BY_TYPE[type] ?? OPS_BY_TYPE.text ?? [];
  const value = filter.value ?? "";
  return (
    <div className="flex flex-wrap items-center gap-1" data-filter>
      <select
        aria-label={t("Filtered column")}
        className={selectClass}
        value={filter.property}
        onChange={(event) => {
          const next = choices.find((c) => c.id === event.target.value);
          const nextOps = OPS_BY_TYPE[next?.type ?? "text"] ?? [];
          onChange({ property: event.target.value, op: nextOps[0] ?? "contains" });
        }}
      >
        {choices.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
          </option>
        ))}
      </select>
      <select
        aria-label={t("Condition")}
        className={selectClass}
        value={filter.op}
        onChange={(event) => {
          const op = event.target.value as FilterOp;
          onChange(NO_VALUE.includes(op) ? { property: filter.property, op } : { ...filter, op });
        }}
      >
        {ops.map((op) => (
          <option key={op} value={op}>
            {OP_LABEL[op]}
          </option>
        ))}
      </select>
      {!NO_VALUE.includes(filter.op) &&
        (type === "select" || type === "multiSelect" ? (
          <select
            aria-label={t("Value")}
            className={selectClass}
            value={String(value)}
            onChange={(event) => onChange({ ...filter, value: event.target.value })}
          >
            <option value="">—</option>
            {property?.options.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </select>
        ) : type === "tags" ? (
          <select
            aria-label={t("Value")}
            className={selectClass}
            value={String(value)}
            onChange={(event) => onChange({ ...filter, value: event.target.value })}
          >
            <option value="">—</option>
            {tags.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        ) : type === "relation" ? (
          <select
            aria-label={t("Value")}
            className={cn(selectClass, "max-w-48")}
            value={String(value)}
            onChange={(event) => onChange({ ...filter, value: event.target.value })}
          >
            <option value="">—</option>
            {(relationRows
              ? tree.children(relationRows).filter((p) => p.kind === "page")
              : [...tree.pages.values()].filter(
                  (p) => (p.kind === "page" || p.kind === "database") && !p.isTemplate,
                )
            )
              .filter((p) => !tree.isInTrash(p.id))
              .sort((a, b) => pageLabel(a.title).localeCompare(pageLabel(b.title)))
              .map((p) => (
                <option key={p.id} value={p.id}>
                  {pageLabel(p.title)}
                </option>
              ))}
          </select>
        ) : type === "person" ? (
          <select
            aria-label={t("Value")}
            className={selectClass}
            value={String(value)}
            onChange={(event) => onChange({ ...filter, value: event.target.value })}
          >
            <option value="">—</option>
            {value !== "" && !members.people.some((p) => p.id === value) && (
              <option value={String(value)}>{members.name(String(value))}</option>
            )}
            {members.people.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        ) : type === "number" ? (
          <NumberInput
            value={typeof value === "number" ? value : undefined}
            onChange={(next) => onChange({ ...filter, value: next ?? "" })}
          />
        ) : (
          <input
            aria-label={t("Value")}
            className={cn(selectClass, "w-32")}
            type={type === "date" ? "date" : "text"}
            value={String(value)}
            onChange={(event) => onChange({ ...filter, value: event.target.value })}
          />
        ))}
      <button
        type="button"
        aria-label={t("Remove the filter")}
        onClick={onRemove}
        className="grid size-7 place-items-center rounded text-fg-faint hover:bg-bg-hover hover:text-fg"
      >
        <X className="size-3.5" />
      </button>
    </div>
  );
}

/**
 * The number of a filter. The field keeps the text as typed: written again from the number
 * at each key, it would lose the decimal separator (#914).
 */
function NumberInput({
  value,
  onChange,
}: {
  value: number | undefined;
  onChange: (value: number | undefined) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <input
      aria-label={t("Value")}
      className={cn(selectClass, "w-32")}
      inputMode="decimal"
      value={draft ?? (value === undefined ? "" : editedNumber(value))}
      onChange={(event) => {
        setDraft(event.target.value);
        const n = parseTyped(event.target.value);
        // Not a number yet ("-", "1."): the filter keeps the last one.
        if (!Number.isNaN(n)) onChange(n ?? undefined);
      }}
      onBlur={() => setDraft(null)}
    />
  );
}

export function SettingButton({
  icon: Icon,
  label,
  count,
}: {
  icon: ComponentType<{ className?: string }>;
  label: string;
  count?: number;
}) {
  return (
    <PopoverTrigger asChild>
      <button
        type="button"
        className={cn(
          "flex h-7 items-center gap-1 rounded-md px-2 text-[13px] text-fg-muted hover:bg-bg-hover hover:text-fg",
          count ? "text-accent" : "",
        )}
      >
        <Icon className="size-3.5" />
        {label}
        {count ? <span className="text-[12px]">({count})</span> : null}
      </button>
    </PopoverTrigger>
  );
}

/** Conditions a row must all meet, to edit. `none`: what an empty list means. */
export function FilterList({
  filters,
  columns,
  none,
  onChange,
}: {
  filters: readonly ViewFilter[];
  columns: PropertySnapshot;
  none: string;
  onChange: (filters: ViewFilter[]) => void;
}) {
  return (
    <>
      <div className="text-[12px] text-fg-faint">
        {filters.length === 0 ? none : t("Rows that meet all these conditions:")}
      </div>
      {filters.map((filter, index) => (
        <FilterRow
          // biome-ignore lint/suspicious/noArrayIndexKey: filters have no id; their place is their identity
          key={index}
          filter={filter}
          columns={columns}
          onChange={(next) => onChange(filters.map((f, i) => (i === index ? next : f)))}
          onRemove={() => onChange(filters.filter((_, i) => i !== index))}
        />
      ))}
      <Button
        size="sm"
        variant="ghost"
        className="justify-start"
        onClick={() => onChange([...filters, { property: TITLE_COLUMN, op: "contains" }])}
      >
        <Plus className="size-3.5" />
        {t("Add a filter")}
      </Button>
    </>
  );
}

function FilterSettings({
  db,
  view,
  columns,
}: {
  db: Y.Doc;
  view: ViewRecord;
  columns: PropertySnapshot;
}) {
  return (
    <Popover>
      <SettingButton icon={Filter} label={t("Filter")} count={view.filters.length} />
      <PopoverContent className="flex w-auto max-w-[calc(100vw-2rem)] flex-col gap-1.5 p-2">
        <FilterList
          filters={view.filters}
          columns={columns}
          none={t("No filter: all rows are shown.")}
          onChange={(filters) => setViewFilters(db, view.id, filters)}
        />
      </PopoverContent>
    </Popover>
  );
}

function SortSettings({
  db,
  view,
  columns,
}: {
  db: Y.Doc;
  view: ViewRecord;
  columns: PropertySnapshot;
}) {
  const set = (sorts: ViewSort[]) => setViewSorts(db, view.id, sorts);
  const choices = columnChoices(columns);
  const unused = choices.filter((c) => !view.sorts.some((s) => s.property === c.id));
  return (
    <Popover>
      <SettingButton icon={ArrowDownUp} label={t("Sort")} count={view.sorts.length} />
      <PopoverContent className="flex w-auto flex-col gap-1.5 p-2">
        {view.sorts.length === 0 && (
          <div className="text-[12px] text-fg-faint">{t("Order of the rows in the database.")}</div>
        )}
        {view.sorts.map((sort, index) => (
          <div key={sort.property} className="flex items-center gap-1" data-sort>
            <select
              aria-label={t("Sorted column")}
              className={selectClass}
              value={sort.property}
              onChange={(event) =>
                set(
                  view.sorts.map((s, i) =>
                    i === index ? { ...s, property: event.target.value } : s,
                  ),
                )
              }
            >
              {choices
                .filter((c) => c.id === sort.property || unused.includes(c))
                .map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
            </select>
            <select
              aria-label={t("Direction")}
              className={selectClass}
              value={sort.direction}
              onChange={(event) =>
                set(
                  view.sorts.map((s, i) =>
                    i === index ? { ...s, direction: event.target.value as "asc" | "desc" } : s,
                  ),
                )
              }
            >
              <option value="asc">{t("Ascending")}</option>
              <option value="desc">{t("Descending")}</option>
            </select>
            <button
              type="button"
              aria-label={t("Remove the sort")}
              onClick={() => set(view.sorts.filter((_, i) => i !== index))}
              className="grid size-7 place-items-center rounded text-fg-faint hover:bg-bg-hover hover:text-fg"
            >
              <X className="size-3.5" />
            </button>
          </div>
        ))}
        {unused[0] && (
          <Button
            size="sm"
            variant="ghost"
            className="justify-start"
            onClick={() =>
              set([...view.sorts, { property: unused[0]?.id ?? TITLE_COLUMN, direction: "asc" }])
            }
          >
            <Plus className="size-3.5" />
            {t("Add a sort")}
          </Button>
        )}
      </PopoverContent>
    </Popover>
  );
}

/** Small button of the Columns list, shown on hover or focus. */
function IconButton({
  label,
  disabled,
  onClick,
  children,
}: {
  label: string;
  disabled: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className="flex size-6 shrink-0 items-center justify-center rounded text-fg-faint opacity-0 group-hover/column:opacity-100 hover:bg-bg-active hover:text-fg focus-visible:opacity-100 disabled:invisible [@media(hover:none)]:opacity-100"
    >
      {children}
    </button>
  );
}

function ColumnSettings({
  db,
  view,
  columns,
}: {
  db: Y.Doc;
  view: ViewRecord;
  columns: PropertySnapshot;
}) {
  const hidden = new Set(view.hidden);
  const shownCount = columns.properties.filter((p) => !hidden.has(p.id)).length;
  const ordered = orderColumns(columns.properties, view.columns);
  const ids = ordered.map((p) => p.id);
  return (
    <Popover>
      <SettingButton
        icon={Columns3}
        label={t("Columns")}
        count={columns.properties.length - shownCount}
      />
      <PopoverContent className="flex w-60 flex-col p-1">
        <div className="px-1.5 py-1 text-[12px] text-fg-faint">{t("Shown columns")}</div>
        {ordered.map((property, index) => (
          <div
            key={property.id}
            className="group/column flex h-7 items-center gap-1 rounded-md pr-0.5 pl-1.5 hover:bg-bg-hover"
          >
            <label className="flex min-w-0 flex-1 items-center gap-2">
              <input
                type="checkbox"
                checked={!hidden.has(property.id)}
                onChange={(event) =>
                  setViewHidden(
                    db,
                    view.id,
                    event.target.checked
                      ? view.hidden.filter((id) => id !== property.id)
                      : [...view.hidden, property.id],
                  )
                }
              />
              <span className="truncate">{property.name}</span>
            </label>
            <IconButton
              label={t("Move {{name}} up", { name: property.name })}
              disabled={index === 0}
              onClick={() => moveColumn(db, view.id, ids, property.id, index - 1)}
            >
              <ArrowUp className="size-3.5" />
            </IconButton>
            <IconButton
              label={t("Move {{name}} down", { name: property.name })}
              disabled={index === ordered.length - 1}
              onClick={() => moveColumn(db, view.id, ids, property.id, index + 1)}
            >
              <ArrowDown className="size-3.5" />
            </IconButton>
          </div>
        ))}
        {columns.properties.length === 0 && (
          <p className="px-1.5 py-1 text-fg-faint">{t("No columns.")}</p>
        )}
      </PopoverContent>
    </Popover>
  );
}

function ViewTab({
  db,
  view,
  active,
  editable,
  canDelete,
  onSelect,
}: {
  db: Y.Doc;
  view: ViewRecord;
  active: boolean;
  editable: boolean;
  canDelete: boolean;
  onSelect: (id: string) => void;
}) {
  const [renaming, setRenaming] = useState(false);
  const Icon = VIEW_ICON[view.type];
  const tabClass = cn(
    "flex h-8 items-center gap-1.5 border-b-2 px-2 text-[13px]",
    active ? "border-fg font-medium text-fg" : "border-transparent text-fg-muted hover:text-fg",
  );
  if (renaming) {
    return (
      <input
        // biome-ignore lint/a11y/noAutofocus: renaming starts from the menu
        autoFocus
        aria-label={t("View name")}
        defaultValue={view.name}
        className="h-7 w-36 rounded-md border border-accent bg-bg px-1.5 text-[13px] outline-none"
        onBlur={(event) => {
          renameView(db, view.id, event.target.value);
          setRenaming(false);
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") event.currentTarget.blur();
          if (event.key === "Escape") setRenaming(false);
        }}
      />
    );
  }
  if (!active || !editable) {
    return (
      <button
        type="button"
        role="tab"
        aria-selected={active}
        className={tabClass}
        onClick={() => onSelect(view.id)}
      >
        <Icon className="size-3.5" />
        {view.name}
      </button>
    );
  }
  // The current view: a click opens its menu.
  return (
    <Menu>
      <MenuTrigger asChild>
        <button type="button" role="tab" aria-selected className={tabClass}>
          <Icon className="size-3.5" />
          {view.name}
        </button>
      </MenuTrigger>
      <MenuContent>
        <MenuItem icon={Pencil} onSelect={() => setRenaming(true)}>
          {t("Rename the view")}
        </MenuItem>
        <MenuItem icon={Copy} onSelect={() => onSelect(duplicateView(db, view.id))}>
          {t("Duplicate the view")}
        </MenuItem>
        {canDelete && (
          <>
            <MenuSeparator />
            <MenuItem icon={Trash2} danger onSelect={() => deleteView(db, view.id)}>
              {t("Delete the view")}
            </MenuItem>
          </>
        )}
      </MenuContent>
    </Menu>
  );
}

export function DatabaseViewBar({
  db,
  views,
  view,
  columns,
  editable,
  types,
  onSelect,
}: {
  db: Y.Doc;
  views: readonly ViewRecord[];
  view: ViewRecord;
  columns: PropertySnapshot;
  editable: boolean;
  /** View types this version can show. */
  types: readonly ViewType[];
  onSelect: (id: string) => void;
}) {
  return (
    <div className="mb-1 flex flex-wrap items-end gap-x-3 border-b border-border">
      <div role="tablist" aria-label={t("Views")} className="flex flex-wrap items-end gap-0.5">
        {views.map((v) => (
          <ViewTab
            key={v.id}
            db={db}
            view={v}
            active={v.id === view.id}
            editable={editable}
            canDelete={views.length > 1}
            onSelect={onSelect}
          />
        ))}
        {editable && (
          <Menu>
            <MenuTrigger asChild>
              <button
                type="button"
                aria-label={t("Add a view")}
                title={t("Add a view")}
                className="mb-0.5 grid size-7 place-items-center rounded text-fg-faint hover:bg-bg-hover hover:text-fg"
              >
                <Plus className="size-3.5" />
              </button>
            </MenuTrigger>
            <MenuContent>
              {types.map((type) => (
                <MenuItem
                  key={type}
                  icon={VIEW_ICON[type]}
                  onSelect={() => onSelect(createView(db, type))}
                >
                  {VIEW_LABEL[type]}
                </MenuItem>
              ))}
            </MenuContent>
          </Menu>
        )}
      </div>
      {editable && (
        <div className="ml-auto flex items-center gap-0.5 pb-0.5">
          <FilterSettings db={db} view={view} columns={columns} />
          <SortSettings db={db} view={view} columns={columns} />
          <ColumnSettings db={db} view={view} columns={columns} />
        </div>
      )}
    </div>
  );
}
