/**
 * Page properties panel (ADR 0014), under the page title: workspace properties with
 * their value for this page, an editor per type, and "Add a property".
 *
 * Which rows show: on an ordinary page, the properties it carries, empty ones included
 * (ADR 0017); on a database row, the columns by their display setting (`always`, `filled`
 * with a value, `hidden` only with "show all").
 */

import { useQueryClient } from "@tanstack/react-query";
import { DateInput, formatDateRange, parseDateValue, safeLinkHref } from "@trameo/editor";
import { currentFormats, zonedInstant, zonedMinute } from "@trameo/i18n";
import {
  cn,
  Menu,
  MenuContent,
  MenuItem,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuSub,
  MenuSubContent,
  MenuSubTrigger,
  MenuTrigger,
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@trameo/ui";
import {
  addOption,
  addPropertyToPage,
  cleanPropertyName,
  clearPropertyValue,
  columnValueType,
  createProperty,
  type DateRange,
  databaseOf,
  deleteOption,
  deleteProperty,
  type FileValue,
  type FormulaError,
  formulaErrorOf,
  hideReverse,
  inPageOrder,
  isComputedType,
  isKnownPropertyType,
  isNumberFormat,
  type KnownPropertyType,
  localDay,
  MAX_PROPERTIES,
  MAX_PROPERTY_NAME,
  MAX_TEXT_VALUE,
  NUMBER_FORMATS,
  type NumberFormat,
  type OptionRecord,
  optionUsage,
  type PageStamps,
  PROPERTY_DISPLAYS,
  PROPERTY_TYPES,
  type PropertyDisplay,
  type PropertyRecord,
  type PropertySnapshot,
  type PropertyValue,
  pagesOf,
  placed,
  readProperties,
  removePropertyFromPage,
  renameOption,
  renameProperty,
  setNumberFormat,
  setOptionColor,
  setPropertyDisplay,
  setPropertyOrder,
  setPropertyValue,
  setRelationTarget,
  setRequired,
  setSingle,
  showReverse,
  type TreeSnapshot,
  utcMinute,
} from "@trameo/workspace";
import {
  ArrowDown,
  ArrowLeft,
  ArrowLeftRight,
  ArrowRight,
  ArrowUp,
  Asterisk,
  AtSign,
  Calculator,
  Calendar,
  CalendarClock,
  CalendarPlus,
  CheckSquare,
  ChevronDown,
  ChevronRight,
  CircleDot,
  Database,
  ExternalLink,
  Eye,
  EyeOff,
  FileText,
  GripVertical,
  Hash,
  Link,
  Link2,
  List,
  ListFilter,
  ListRestart,
  Paperclip,
  Pencil,
  Plus,
  Sigma,
  Text,
  Trash2,
  TriangleAlert,
  UserRound,
  UserRoundPen,
  UserRoundPlus,
  X,
} from "lucide-react";
import {
  type ComponentType,
  type KeyboardEvent as ReactKeyboardEvent,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react";
import type * as Y from "yjs";
import { api } from "./api.ts";
import { useDateSettings } from "./dates.ts";
import { FilesDisplay, FilesValue } from "./file-values.tsx";
import { FormulaDialog, formulaErrorMessage } from "./formula.tsx";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { useMoment } from "./moment.ts";
import { navigateToPage, pagePath } from "./navigation.ts";
import { editedNumber, parseTyped } from "./number-text.ts";
import { formatNumber, NUMBER_FORMAT_LABEL } from "./numbers.ts";
import { useLeftOut, useRowsNotOffered } from "./offered-rows.ts";
import { creatableName, enterChoice, matchingOptions, pickOption } from "./option-picker.ts";
import { usePageTitles } from "./page-titles.ts";
import { useMembers } from "./people.ts";
import { usePropertyDrag } from "./property-drag.ts";
import { RelationFilterDialog } from "./RowsOffered.tsx";
import { RetypeSub } from "./retype.tsx";
import { RollupDialog, rollupErrorMessage } from "./rollup.tsx";
import { renameInTemplate } from "./row-template.tsx";
import { type User, useUser } from "./session.tsx";
import { holdDocument, useDocument } from "./sync.ts";
import { openPageInNewTab } from "./tabs.tsx";
import { ColorPicker, tagStyle } from "./tags.tsx";
import { useProperties, useWorkspace } from "./workspace.tsx";

export const PROPERTY_TYPE_LABEL: Record<KnownPropertyType, string> = {
  get text() {
    return t("Text");
  },
  get number() {
    return t("Number");
  },
  get checkbox() {
    return t("Checkbox");
  },
  get date() {
    return t("Date");
  },
  get select() {
    return t("Select");
  },
  get multiSelect() {
    return t("Multi-select");
  },
  get url() {
    return t("Link (URL)");
  },
  get email() {
    return t("Email");
  },
  get person() {
    return t("Person");
  },
  get relation() {
    return t("Relation");
  },
  get files() {
    return t("Files");
  },
  get createdTime() {
    return t("Created time");
  },
  get editedTime() {
    return t("Edited time");
  },
  get createdBy() {
    return t("Created by");
  },
  get editedBy() {
    return t("Edited by");
  },
  get formula() {
    return t("Formula");
  },
  get reverseRelation() {
    return t("Reverse relation");
  },
  get rollup() {
    return t("Rollup");
  },
};

const TYPE_ICON: Record<KnownPropertyType, ComponentType<{ className?: string }>> = {
  text: Text,
  number: Hash,
  checkbox: CheckSquare,
  date: Calendar,
  select: CircleDot,
  multiSelect: List,
  url: Link,
  email: AtSign,
  person: UserRound,
  relation: Link2,
  files: Paperclip,
  createdTime: CalendarPlus,
  editedTime: CalendarClock,
  createdBy: UserRoundPlus,
  editedBy: UserRoundPen,
  formula: Sigma,
  reverseRelation: ArrowLeftRight,
  rollup: Calculator,
};

const DISPLAY_LABEL: Record<PropertyDisplay, string> = {
  get always() {
    return t("Always show");
  },
  get filled() {
    return t("Show when filled");
  },
  get hidden() {
    return t("Hide");
  },
};

function isPropertyDisplay(value: string): value is PropertyDisplay {
  return (PROPERTY_DISPLAYS as readonly string[]).includes(value);
}

/** The current display setting, shown on the "In row pages" sub-menu trigger. */
const IN_ROW_PAGES: Record<PropertyDisplay, string> = {
  get always() {
    return t("always");
  },
  get filled() {
    return t("when filled");
  },
  get hidden() {
    return t("hidden");
  },
};

function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
}

export function TypeIcon({ type, className }: { type: string; className?: string }) {
  const Icon = isKnownPropertyType(type) ? TYPE_ICON[type] : Text;
  return <Icon className={cn("size-3.5 shrink-0", className)} />;
}

/**
 * Whether the properties at the top of pages are shown (#157): hidden behind a button by
 * default, the choice kept in the account (shown at once, confirmed by the server).
 */
function useShowProperties(): [boolean, (show: boolean) => void] {
  const user = useUser();
  const queryClient = useQueryClient();
  const show = user.preferences?.show_properties ?? false;
  const set = (next: boolean) => {
    type SessionData = { user: User | null; setup_required: boolean };
    const previous = queryClient.getQueryData<SessionData>(["session"]);
    if (previous?.user) {
      queryClient.setQueryData<SessionData>(["session"], {
        ...previous,
        user: {
          ...previous.user,
          preferences: { ...previous.user.preferences, show_properties: next },
        },
      });
    }
    void api
      .PATCH("/api/v1/me", { body: { preferences: { show_properties: next } } })
      .then(({ error }) => {
        if (error) void queryClient.invalidateQueries({ queryKey: ["session"] });
      });
  };
  return [show, set];
}

const NO_ORDER: readonly string[] = [];

const TOGGLE_CLASS =
  "inline-flex h-6 items-center gap-1 rounded-md px-1.5 text-[12px] text-fg-faint hover:bg-bg-hover hover:text-fg";

export function PropertiesPanel({
  doc,
  pageId,
  raw,
  page,
  properties,
  editable,
  prepare,
  usage,
}: {
  doc: Y.Doc;
  pageId: string;
  /** Raw `prop:` values of the page (`PageRecord.props`). */
  raw: Readonly<Record<string, unknown>>;
  /** The page itself: values of the computed properties (ADR 0022). */
  page?: PageStamps | undefined;
  properties: PropertySnapshot;
  editable: boolean;
  /**
   * A database row: it has every column, shown by their display setting, and creates its
   * value entry before a write. Without it, the page shows the properties it carries.
   */
  prepare?: () => void;
  /** Number of pages carrying each property: the most used are offered first. */
  usage?: ReadonlyMap<string, number>;
}) {
  const { tree, doc: root } = useWorkspace();
  const members = useMembers();
  const titles = usePageTitles();
  const moment = useMoment();
  // biome-ignore lint/correctness/useExhaustiveDependencies: `moment` is what `today()` and `now()` read.
  const values = useMemo(
    () => properties.values(raw, page, { names: members.name, titles }),
    [properties, raw, page, members.name, titles, moment],
  );
  const row = prepare !== undefined;
  // Row pages only: the columns hidden by their display, shown on demand.
  const [showAll, setShowAll] = useState(false);
  // biome-ignore lint/correctness/useExhaustiveDependencies: reset when another page opens.
  useEffect(() => setShowAll(false), [pageId]);

  // The page's own order (#396), or the one of the workspace or of the columns.
  const own = tree.get(pageId)?.propertyOrder ?? NO_ORDER;
  const all = inPageOrder(row ? properties.properties : properties.carried(raw), own);
  const shown = row
    ? all.filter(
        (p) =>
          showAll ||
          (p.display !== "hidden" &&
            ((p.display === "always" && (editable || values.has(p.id))) || values.has(p.id))),
      )
    : all;
  const hiddenCount = row ? properties.properties.length - shown.length : 0;
  const [open, setOpen] = useShowProperties();
  const reorder = editable && root !== null && shown.length > 1;
  const place = (id: string, target: string, after: boolean) => {
    if (!root) return;
    const ids = all.map((p) => p.id);
    setPropertyOrder(root, pageId, placed(ids, id, target, after));
  };
  const drag = usePropertyDrag<HTMLDivElement>(
    shown.map((p) => p.id),
    place,
  );
  if (shown.length === 0 && !editable) return null;
  if (shown.length > 0 && !open) {
    return (
      <div className="mb-5 print:hidden">
        <button
          type="button"
          className={TOGGLE_CLASS}
          data-properties-toggle=""
          aria-expanded={false}
          onClick={() => setOpen(true)}
        >
          <ChevronRight className="size-3.5" />
          {t("{{count}} properties", { count: shown.length })}
        </button>
      </div>
    );
  }

  const step = (neighbour: PropertyRecord | undefined, property: PropertyRecord, after: boolean) =>
    neighbour ? () => place(property.id, neighbour.id, after) : null;

  const set = (property: PropertyRecord, value: PropertyValue | undefined) => {
    if (row) {
      prepare();
      setPropertyValue(doc, pageId, property.id, value);
    } else if (value === undefined) {
      // Emptied: the page keeps the property (ADR 0017).
      clearPropertyValue(doc, pageId, property.id);
    } else {
      setPropertyValue(doc, pageId, property.id, value);
    }
  };

  return (
    <section aria-label={t("Properties")} className="mb-5 text-[13px]">
      <div ref={drag.ref} className="flex flex-col gap-0.5">
        {shown.map((property, index) => (
          <div
            key={property.id}
            data-property={property.name}
            data-property-id={property.id}
            className={cn(
              "group/property relative grid grid-cols-[minmax(8rem,12rem)_1fr] items-start gap-2",
              drag.dragged === property.id && "opacity-50",
              drag.drop(property.id) === "before" && "shadow-[inset_0_2px_0_var(--tr-accent)]",
              drag.drop(property.id) === "after" && "shadow-[inset_0_-2px_0_var(--tr-accent)]",
            )}
          >
            {reorder && (
              <button
                type="button"
                // By the keyboard, the menu of the property moves it.
                tabIndex={-1}
                aria-label={t("Drag to move {{name}}", { name: property.name })}
                title={t("Drag to move {{name}}", { name: property.name })}
                className="absolute top-1 -left-5 grid size-5 cursor-grab touch-none place-items-center rounded text-fg-faint opacity-0 group-hover/property:opacity-100 hover:bg-bg-hover hover:text-fg active:cursor-grabbing pointer-coarse:opacity-100 print:hidden"
                {...drag.handle(property.id)}
              >
                <GripVertical className="size-3.5" />
              </button>
            )}
            <PropertyName
              doc={doc}
              property={property}
              editable={editable}
              databaseId={row ? databaseOf(tree, pageId) : null}
              onRemove={row ? undefined : () => removePropertyFromPage(doc, pageId, property.id)}
              onPlace={
                reorder
                  ? {
                      up: step(shown[index - 1], property, false),
                      down: step(shown[index + 1], property, true),
                      reset:
                        own.length > 0 ? () => root && setPropertyOrder(root, pageId, null) : null,
                      columns: row,
                    }
                  : undefined
              }
            />
            <div className="min-h-7 min-w-0">
              <ValueEditor
                doc={doc}
                property={property}
                value={values.get(property.id)}
                error={formulaErrorOf(values, property.id)}
                editable={editable}
                onChange={(value) => set(property, value)}
                pageId={pageId}
              />
            </div>
          </div>
        ))}
      </div>
      <div className="flex items-center gap-2 pt-0.5 print:hidden">
        {shown.length > 0 && (
          <button
            type="button"
            className={TOGGLE_CLASS}
            aria-expanded={true}
            onClick={() => setOpen(false)}
          >
            <ChevronDown className="size-3.5" />
            {t("Hide properties")}
          </button>
        )}
        {editable && (
          <AddProperty
            properties={properties}
            shown={new Set(shown.map((p) => p.id))}
            onAdd={(id) => {
              if (row) {
                setShowAll(true);
              } else {
                addPropertyToPage(doc, pageId, id);
              }
            }}
            doc={doc}
            usage={usage}
          />
        )}
        {hiddenCount > 0 && !showAll && (
          <button
            type="button"
            className="inline-flex h-6 items-center gap-1 rounded-md px-1.5 text-[12px] text-fg-faint hover:bg-bg-hover hover:text-fg"
            onClick={() => setShowAll(true)}
          >
            <Eye className="size-3.5" />
            {hiddenCount === 1
              ? t("1 other property")
              : t("{{count}} other properties", { count: hiddenCount })}
          </button>
        )}
        {showAll && (
          <button
            type="button"
            className="inline-flex h-6 items-center gap-1 rounded-md px-1.5 text-[12px] text-fg-faint hover:bg-bg-hover hover:text-fg"
            onClick={() => setShowAll(false)}
          >
            <EyeOff className="size-3.5" />
            {t("Hide empty properties")}
          </button>
        )}
      </div>
    </section>
  );
}

export function PropertyName({
  doc,
  property,
  editable,
  column = false,
  onHideColumn,
  onMoveColumn,
  onRemove,
  onPlace,
  databaseId = null,
}: {
  doc: Y.Doc;
  property: PropertyRecord;
  editable: boolean;
  /** A column of this database: its template's variables follow a rename (#347). */
  databaseId?: string | null;
  /**
   * A database column header: the property can be made required, and its display in
   * row pages moves under its own sub-menu, the menu acting on the table itself.
   */
  column?: boolean;
  /** A table column: it can be hidden in the current view (#41). */
  onHideColumn?: (() => void) | undefined;
  /** A table column: it can move left or right in the current view (#199). */
  onMoveColumn?: { left: (() => void) | null; right: (() => void) | null } | undefined;
  /** An ordinary page: the property can be removed from it, and has no display setting. */
  onRemove?: (() => void) | undefined;
  /** A page: the property moves in it (#396), `reset` drops the page's own order. */
  onPlace?:
    | {
        up: (() => void) | null;
        down: (() => void) | null;
        reset: (() => void) | null;
        /** A database row, which follows the order of the columns without its own. */
        columns: boolean;
      }
    | undefined;
}) {
  const { doc: root, tree } = useWorkspace();
  const [renaming, setRenaming] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [formulaOpen, setFormulaOpen] = useState(false);
  const [rollupOpen, setRollupOpen] = useState(false);
  const [filtering, setFiltering] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const label = (
    <>
      <TypeIcon type={property.type} className="shrink-0 text-fg-faint" />
      <span className="min-w-0 truncate">{property.name}</span>
      {column && property.required && (
        <span className="shrink-0 text-danger" title={t("Required")}>
          *
        </span>
      )}
    </>
  );
  if (!editable) {
    return (
      <div
        title={property.name}
        className="flex h-7 min-w-0 max-w-full items-center gap-1.5 overflow-hidden text-fg-muted"
      >
        {label}
      </div>
    );
  }
  if (renaming) {
    return (
      <div className="flex flex-col">
        <input
          // biome-ignore lint/a11y/noAutofocus: the field opens to rename the property.
          autoFocus
          aria-label={t("Property name")}
          defaultValue={property.name}
          maxLength={MAX_PROPERTY_NAME}
          className="h-7 rounded-md border border-accent bg-bg px-1.5 outline-none"
          onBlur={(event) => {
            const before = property.name;
            const result = renameProperty(doc, property.id, event.target.value);
            const after = readProperties(doc).get(property.id)?.name;
            if (result === "renamed" && root && databaseId && after) {
              renameInTemplate(root, databaseId, before, after);
            }
            setError(result === "taken" ? t("This name is already taken") : null);
            setRenaming(false);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter") event.currentTarget.blur();
            if (event.key === "Escape") setRenaming(false);
          }}
        />
      </div>
    );
  }
  if (confirm) {
    return (
      <div className="flex h-7 items-center gap-1 text-[12px]">
        <button
          type="button"
          className="rounded-md bg-danger/10 px-1.5 py-0.5 text-danger hover:bg-danger/20"
          onClick={() => {
            if (property.type === "relation" && property.relationTo && databaseId) {
              void hideReverseIn(property.relationTo, databaseId, property.id);
            }
            deleteProperty(doc, property.id);
          }}
        >
          {t("Delete from all pages")}
        </button>
        <button
          type="button"
          className="rounded-md px-1.5 py-0.5 text-fg-muted hover:bg-bg-hover"
          onClick={() => setConfirm(false)}
        >
          {t("Cancel")}
        </button>
      </div>
    );
  }
  return (
    <Menu>
      <MenuTrigger asChild>
        <button
          type="button"
          // The name may be cut in a narrow column (#436): the whole name on hover. The
          // label never grows wider than its name, so that the rest of a column header is
          // left to drag the column by.
          title={error ?? property.name}
          className="flex h-7 min-w-0 max-w-full items-center gap-1.5 overflow-hidden rounded-md px-1 text-left text-fg-muted hover:bg-bg-hover"
        >
          {label}
        </button>
      </MenuTrigger>
      <MenuContent>
        {/* A reverse relation is named after its source (ADR 0054). */}
        {property.type !== "reverseRelation" && (
          <MenuItem icon={Pencil} onSelect={() => setRenaming(true)}>
            {t("Rename")}
          </MenuItem>
        )}
        {property.type === "formula" && (
          <MenuItem icon={Sigma} onSelect={() => setFormulaOpen(true)}>
            {t("Edit the formula…")}
          </MenuItem>
        )}
        {property.type === "rollup" && (
          <MenuItem icon={Calculator} onSelect={() => setRollupOpen(true)}>
            {t("Edit the rollup…")}
          </MenuItem>
        )}
        <MenuSeparator />
        {column && !isComputedType(property.type) && (
          <MenuItem
            icon={Asterisk}
            onSelect={() => setRequired(doc, property.id, !property.required)}
            aria-checked={property.required}
          >
            <span className="flex-1">{t("Required")}</span>
            {property.required && <span aria-hidden>✓</span>}
          </MenuItem>
        )}
        {property.type === "person" && (
          <MenuItem
            icon={UserRound}
            onSelect={() => setSingle(doc, property.id, !property.single)}
            aria-checked={property.single}
          >
            <span className="flex-1">{t("One person only")}</span>
            {property.single && <span aria-hidden>✓</span>}
          </MenuItem>
        )}
        {property.type === "relation" && (
          <>
            <MenuItem
              icon={Link2}
              onSelect={() => setSingle(doc, property.id, !property.single)}
              aria-checked={property.single}
            >
              <span className="flex-1">{t("One page only")}</span>
              {property.single && <span aria-hidden>✓</span>}
            </MenuItem>
            <RelationTargetSub doc={doc} property={property} databaseId={databaseId} />
            {property.relationTo && tree.get(property.relationTo) && (
              <MenuItem icon={ListFilter} onSelect={() => setFiltering(true)}>
                <span className="flex-1">{t("Filter the rows offered…")}</span>
                {property.relationFilters.length > 0 && (
                  <span className="text-fg-faint">({property.relationFilters.length})</span>
                )}
              </MenuItem>
            )}
            {property.relationTo && databaseId && (
              <ReverseToggle property={property} target={property.relationTo} source={databaseId} />
            )}
          </>
        )}
        {onPlace?.up && (
          <MenuItem icon={ArrowUp} onSelect={onPlace.up}>
            {t("Move up")}
          </MenuItem>
        )}
        {onPlace?.down && (
          <MenuItem icon={ArrowDown} onSelect={onPlace.down}>
            {t("Move down")}
          </MenuItem>
        )}
        {onPlace?.reset && (
          <MenuItem icon={ListRestart} onSelect={onPlace.reset}>
            {onPlace.columns ? t("Use the order of the columns") : t("Use the workspace order")}
          </MenuItem>
        )}
        {onRemove && (
          <MenuItem icon={X} onSelect={onRemove}>
            {t("Remove from this page")}
          </MenuItem>
        )}
        {onHideColumn && (
          <MenuItem icon={EyeOff} onSelect={onHideColumn}>
            {t("Hide in this view")}
          </MenuItem>
        )}
        {onMoveColumn?.left && (
          <MenuItem icon={ArrowLeft} onSelect={onMoveColumn.left}>
            {t("Move left")}
          </MenuItem>
        )}
        {onMoveColumn?.right && (
          <MenuItem icon={ArrowRight} onSelect={onMoveColumn.right}>
            {t("Move right")}
          </MenuItem>
        )}
        {!onRemove &&
          (column ? (
            // The display setting changes the panel of row pages, not the table (#41).
            <MenuSub>
              <MenuSubTrigger icon={property.display === "hidden" ? EyeOff : Eye}>
                {t("In row pages: {{display}}", { display: IN_ROW_PAGES[property.display] })}
              </MenuSubTrigger>
              <MenuSubContent aria-label={t("Display in row pages")}>
                <MenuRadioGroup
                  value={property.display}
                  onValueChange={(display) => {
                    if (isPropertyDisplay(display)) setPropertyDisplay(doc, property.id, display);
                  }}
                >
                  {PROPERTY_DISPLAYS.map((display) => (
                    <MenuRadioItem key={display} value={display}>
                      {DISPLAY_LABEL[display]}
                    </MenuRadioItem>
                  ))}
                </MenuRadioGroup>
              </MenuSubContent>
            </MenuSub>
          ) : (
            PROPERTY_DISPLAYS.map((display) => (
              <MenuItem
                key={display}
                icon={display === "hidden" ? EyeOff : Eye}
                onSelect={() => setPropertyDisplay(doc, property.id, display)}
                aria-checked={property.display === display}
              >
                <span className="flex-1">{DISPLAY_LABEL[display]}</span>
                {property.display === display && <span aria-hidden>✓</span>}
              </MenuItem>
            ))
          ))}
        <MenuSeparator />
        <RetypeSub doc={doc} property={property} />
        {property.type === "number" && (
          <MenuSub>
            <MenuSubTrigger icon={Hash}>
              {t("Format: {{format}}", { format: NUMBER_FORMAT_LABEL[property.numberFormat] })}
            </MenuSubTrigger>
            <MenuSubContent aria-label={t("Number format")}>
              <MenuRadioGroup
                value={property.numberFormat}
                onValueChange={(format) => {
                  if (isNumberFormat(format)) setNumberFormat(doc, property.id, format);
                }}
              >
                {NUMBER_FORMATS.map((format) => (
                  <MenuRadioItem key={format} value={format}>
                    {NUMBER_FORMAT_LABEL[format]}
                  </MenuRadioItem>
                ))}
              </MenuRadioGroup>
            </MenuSubContent>
          </MenuSub>
        )}
        <MenuSeparator />
        <MenuItem icon={Trash2} danger onSelect={() => setConfirm(true)}>
          {t("Delete the property…")}
        </MenuItem>
      </MenuContent>
      {formulaOpen && (
        <FormulaDialog doc={doc} property={property} onClose={() => setFormulaOpen(false)} />
      )}
      {rollupOpen && (
        <RollupDialog
          doc={doc}
          property={property}
          columns={readProperties(doc)}
          onClose={() => setRollupOpen(false)}
        />
      )}
      {filtering && property.relationTo && (
        <RelationFilterDialog
          doc={doc}
          property={property}
          database={property.relationTo}
          onClose={() => setFiltering(false)}
        />
      )}
    </Menu>
  );
}

const fieldClass =
  "h-7 w-full min-w-0 rounded-md border border-transparent bg-transparent px-1.5 outline-none hover:bg-bg-hover focus:border-accent focus:bg-bg";

export function ValueEditor({
  doc,
  property,
  value,
  editable,
  onChange,
  error,
  pageId,
}: {
  doc: Y.Doc;
  property: PropertyRecord;
  value: PropertyValue | undefined;
  editable: boolean;
  onChange: (value: PropertyValue | undefined) => void;
  /** Error of a formula (#94), shown instead of its value. */
  error?: FormulaError | undefined;
  /** The page holding the value, when known. */
  pageId?: string | undefined;
}) {
  const type = property.type;
  const rollupError = type === "rollup" ? (property.rollupError ?? error?.code) : null;
  if (rollupError) {
    const message = rollupErrorMessage(rollupError);
    return (
      <span className="flex min-h-7 items-center gap-1 px-1.5 text-danger" title={message}>
        <TriangleAlert className="size-3.5" aria-hidden />
        <span className="text-[12px]">{t("Error")}</span>
        <span className="sr-only">{message}</span>
      </span>
    );
  }
  if (error) {
    const message = formulaErrorMessage(error);
    return (
      <span className="flex min-h-7 items-center gap-1 px-1.5 text-danger" title={message}>
        <TriangleAlert className="size-3.5" aria-hidden />
        <span className="text-[12px]">{t("Error")}</span>
        <span className="sr-only">{message}</span>
      </span>
    );
  }
  if (isComputedType(type)) {
    // Read from the page (ADR 0022) or computed (#94), never edited.
    return (
      <span
        className="flex min-h-7 items-center px-1.5"
        title={
          type === "formula"
            ? t("Computed by a formula")
            : type === "rollup"
              ? t("Computed over the linked rows")
              : t("Filled in automatically")
        }
      >
        {value === undefined ? (
          <span className="text-fg-faint">—</span>
        ) : (
          <ValueDisplay property={property} value={value} />
        )}
      </span>
    );
  }
  if (!isKnownPropertyType(type)) {
    return (
      <span className="flex h-7 items-center px-1.5 text-fg-faint">{t("Unsupported type")}</span>
    );
  }
  switch (type) {
    case "text":
    case "url":
    case "email":
      return (
        <TextValue
          type={type}
          name={property.name}
          value={typeof value === "string" ? value : ""}
          editable={editable}
          onChange={onChange}
        />
      );
    case "number":
      return (
        <NumberValue
          name={property.name}
          format={property.numberFormat}
          value={typeof value === "number" ? value : undefined}
          editable={editable}
          onChange={onChange}
        />
      );
    case "checkbox":
      return (
        <label className="flex h-7 items-center px-1.5">
          <input
            type="checkbox"
            aria-label={property.name}
            checked={value === true}
            disabled={!editable}
            onChange={(event) => onChange(event.target.checked)}
          />
        </label>
      );
    case "date":
      return (
        <DateValue
          name={property.name}
          value={
            typeof value === "object" && !Array.isArray(value) ? (value as DateRange) : undefined
          }
          editable={editable}
          onChange={onChange}
        />
      );
    case "select":
    case "multiSelect":
      return (
        <SelectValue
          doc={doc}
          property={property}
          selected={
            typeof value === "string" ? [value] : Array.isArray(value) ? (value as string[]) : []
          }
          editable={editable}
          onChange={onChange}
        />
      );
    case "files":
      return (
        <FilesValue
          property={property}
          items={Array.isArray(value) ? (value as readonly FileValue[]) : []}
          editable={editable}
          onChange={onChange}
        />
      );
    case "person":
      return (
        <PersonValue
          property={property}
          selected={Array.isArray(value) ? (value as string[]) : []}
          editable={editable}
          onChange={onChange}
        />
      );
    case "relation":
      return (
        <RelationValue
          property={property}
          selected={Array.isArray(value) ? (value as string[]) : []}
          editable={editable}
          onChange={onChange}
          pageId={pageId}
        />
      );
  }
}

/**
 * The pages a relation may link to: the rows of its database, or any page. `leftOut`: the
 * rows not offered, by the filters of the relation (#1011) or, for a relation to any page,
 * by the setting of their database (#1010).
 */
function relationCandidates(
  tree: TreeSnapshot,
  property: PropertyRecord,
  leftOut: () => ReadonlySet<string>,
) {
  const all = property.relationTo
    ? tree.children(property.relationTo).filter((p) => p.kind === "page")
    : [...tree.pages.values()].filter(
        (p) => (p.kind === "page" || p.kind === "database") && !p.isTemplate,
      );
  return all.filter((p) => !tree.isInTrash(p.id) && !leftOut().has(p.id));
}

/** A page linked by a relation: its title, opening the page (#318). */
export function RelationChip({
  id,
  title,
  onRemove,
  knot = false,
}: {
  id: string;
  title: string;
  onRemove?: (() => void) | undefined;
  /** The page links to itself. */
  knot?: boolean;
}) {
  return (
    <span
      className="inline-flex h-6 max-w-56 items-center gap-1 rounded-md bg-bg-subtle px-1.5 text-[12px]"
      title={
        knot ? t("Linked to itself: finally a relationship that won't disappoint.") : undefined
      }
    >
      {knot ? <Knot /> : <FileText className="size-3 shrink-0 text-fg-faint" aria-hidden />}
      <a
        href={pagePath(id)}
        className="truncate hover:underline"
        onClick={(event) => {
          event.stopPropagation();
          // With another modifier, the browser's own way (new window, download).
          if (event.shiftKey || event.altKey) return;
          event.preventDefault();
          if (event.ctrlKey || event.metaKey) openPageInNewTab(id);
          else navigateToPage(id);
        }}
      >
        {title}
      </a>
      {onRemove && (
        <button
          type="button"
          aria-label={t("Remove {{name}}", { name: title })}
          className="-mr-0.5 rounded-sm opacity-60 hover:opacity-100"
          onClick={(event) => {
            event.stopPropagation();
            onRemove();
          }}
        >
          <X className="size-3" />
        </button>
      )}
    </span>
  );
}

/** A thread drawn into a loop, then tied. */
function Knot() {
  const still =
    typeof window !== "undefined" &&
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  return (
    <svg
      viewBox="0 0 16 16"
      className="size-3 shrink-0 text-accent"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      aria-hidden
    >
      <path
        d="M1 11 C5 11 6 3 9.5 3 C13 3 13 9 9.5 9 C6 9 7 13 15 13"
        pathLength="1"
        strokeDasharray="1"
        strokeDashoffset={still ? 0 : 1}
      >
        {!still && (
          <animate
            attributeName="stroke-dashoffset"
            from="1"
            to="0"
            dur="1.4s"
            fill="freeze"
            calcMode="spline"
            keySplines="0.4 0 0.2 1"
          />
        )}
      </path>
    </svg>
  );
}

function RelationValue({
  property,
  selected,
  editable,
  onChange,
  pageId,
}: {
  property: PropertyRecord;
  selected: readonly string[];
  editable: boolean;
  onChange: (value: PropertyValue | undefined) => void;
  pageId?: string | undefined;
}) {
  const { tree } = useWorkspace();
  const titles = usePageTitles();
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const field = useFieldPopover((open) => {
    setOpen(open);
    if (!open) setQuery("");
  });
  const { relationTo, relationFilters } = property;
  const filtered = open && relationTo !== null && relationFilters.length > 0;
  const own = useLeftOut(filtered ? [{ database: relationTo, filters: relationFilters }] : []);
  const notOffered = useRowsNotOffered(open && relationTo === null);
  const leftOut = relationTo === null ? notOffered : own.leftOut;
  // A page deleted since is not shown.
  const shown = selected.filter((id) => titles(id) !== "");
  const chips = (remove: boolean) =>
    shown.map((id) => (
      <RelationChip
        key={id}
        id={id}
        title={titles(id)}
        knot={id === pageId}
        onRemove={
          remove
            ? () => {
                const rest = selected.filter((s) => s !== id);
                onChange(rest.length ? rest : undefined);
              }
            : undefined
        }
      />
    ));
  if (!editable)
    return <div className="flex min-h-7 flex-wrap items-center gap-1 px-1.5">{chips(false)}</div>;
  const wanted = fold(query.trim());
  const found = (open ? relationCandidates(tree, property, leftOut) : [])
    .filter((p) => fold(p.title).includes(wanted))
    .sort((a, b) => pageLabel(a.title).localeCompare(pageLabel(b.title)))
    .slice(0, 50);
  const toggle = (id: string) => {
    if (selected.includes(id)) {
      const rest = selected.filter((s) => s !== id);
      onChange(rest.length ? rest : undefined);
    } else {
      onChange(property.single ? [id] : [...selected, id]);
    }
  };
  return (
    <Popover {...field.root}>
      <PopoverTrigger asChild>
        <button
          ref={field.triggerRef}
          type="button"
          aria-label={t("{{name}}: {{value}}", {
            name: property.name,
            value: shown.map(titles).join(", ") || t("empty"),
          })}
          className="flex min-h-7 w-full flex-wrap items-center gap-1 rounded-md px-1.5 py-0.5 text-left hover:bg-bg-hover"
        >
          {shown.length ? chips(false) : <span className="text-fg-faint">{t("Empty")}</span>}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-80" {...field.content}>
        <div className="flex flex-col gap-1">
          {shown.length > 0 && <div className="flex flex-wrap gap-1 pb-1">{chips(true)}</div>}
          <input
            aria-label={t("Search a page")}
            placeholder={t("Search a page…")}
            value={query}
            className="h-7 rounded-md border border-border bg-bg px-2 outline-none focus:border-accent"
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || !found[0]) return;
              event.preventDefault();
              toggle(found[0].id);
            }}
          />
          <ul aria-label={t("Pages")} className="flex max-h-64 flex-col overflow-y-auto">
            {found.map((page) => (
              <li key={page.id}>
                <button
                  type="button"
                  role="menuitemcheckbox"
                  aria-checked={selected.includes(page.id)}
                  className="flex h-8 w-full items-center gap-2 rounded-md px-1.5 text-left hover:bg-bg-hover"
                  onClick={() => toggle(page.id)}
                >
                  <FileText className="size-3.5 shrink-0 text-fg-faint" aria-hidden />
                  <span className="truncate">{pageLabel(page.title)}</span>
                  {selected.includes(page.id) && (
                    <span aria-hidden className="ml-auto text-accent">
                      ✓
                    </span>
                  )}
                </button>
              </li>
            ))}
            {found.length === 0 && (
              <li className="px-1.5 py-1 text-fg-faint">{t("No page found")}</li>
            )}
          </ul>
          {filtered && (!own.loaded || leftOut().size > 0) && (
            <p role="status" className="px-1.5 text-[12px] text-fg-faint">
              {own.loaded
                ? t("A filter limits the rows offered.")
                : t("The rows are offered once their database is on this device.")}
            </p>
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}

/** The pages a relation links to: any page, or the rows of a database (#318). */
/**
 * Deletes the reverse column of a relation from the database it targeted (ADR 0054). Best
 * effort: a column left behind is not shown, its relation being gone.
 */
async function hideReverseIn(target: string, source: string, property: string): Promise<void> {
  try {
    const document = await holdDocument(target);
    try {
      hideReverse(document.doc, source, property);
    } finally {
      document.release();
    }
  } catch {
    // Not reachable now: hidden at read time.
  }
}

/** Shows a relation limited to a database in that database, or hides it (ADR 0054). */
function ReverseToggle({
  property,
  target,
  source,
}: {
  property: PropertyRecord;
  target: string;
  source: string;
}) {
  const { tree } = useWorkspace();
  const opened = useDocument(target);
  const targetDoc = opened.loaded && opened.denied === null ? (opened.document?.doc ?? null) : null;
  const columns = useProperties(targetDoc);
  const shown = columns.properties.some(
    (c) => c.reverseOf?.database === source && c.reverseOf.property === property.id,
  );
  return (
    <MenuItem
      icon={ArrowLeftRight}
      disabled={targetDoc === null}
      aria-checked={shown}
      onSelect={() => {
        if (!targetDoc) return;
        if (shown) hideReverse(targetDoc, source, property.id);
        else showReverse(targetDoc, source, property.id, pageLabel(tree.get(source)?.title ?? ""));
      }}
    >
      <span className="flex-1">{t("Show in the linked database")}</span>
      {shown && <span aria-hidden>✓</span>}
    </MenuItem>
  );
}

function RelationTargetSub({
  doc,
  property,
  databaseId,
}: {
  doc: Y.Doc;
  property: PropertyRecord;
  databaseId: string | null;
}) {
  const { tree } = useWorkspace();
  // A new target: the reverse column shown in the former one goes (ADR 0054).
  const retarget = (next: string | null) => {
    if (property.relationTo && databaseId && property.relationTo !== next) {
      void hideReverseIn(property.relationTo, databaseId, property.id);
    }
    setRelationTarget(doc, property.id, next);
  };
  const databases = [...tree.pages.values()]
    .filter((p) => p.kind === "database" && !tree.isInTrash(p.id) && !p.isTemplate)
    .sort((a, b) => pageLabel(a.title).localeCompare(pageLabel(b.title)));
  const current = property.relationTo ? tree.get(property.relationTo) : undefined;
  return (
    <MenuSub>
      <MenuSubTrigger icon={Database}>
        <span className="flex-1">{t("Links to")}</span>
        <span className="truncate text-fg-faint">
          {current ? pageLabel(current.title) : t("Any page")}
        </span>
      </MenuSubTrigger>
      <MenuSubContent className="max-h-80 overflow-y-auto">
        <MenuItem onSelect={() => retarget(null)} aria-checked={!property.relationTo}>
          <span className="flex-1">{t("Any page")}</span>
          {!property.relationTo && <span aria-hidden>✓</span>}
        </MenuItem>
        {databases.length > 0 && <MenuSeparator />}
        {databases.map((database) => (
          <MenuItem
            key={database.id}
            onSelect={() => retarget(database.id)}
            aria-checked={property.relationTo === database.id}
          >
            <span className="flex-1 truncate">
              {t("Rows of {{name}}", { name: pageLabel(database.title) })}
            </span>
            {property.relationTo === database.id && <span aria-hidden>✓</span>}
          </MenuItem>
        ))}
      </MenuSubContent>
    </MenuSub>
  );
}

function initial(name: string): string {
  return [...name.trim()][0]?.toUpperCase() ?? "?";
}

/** A person: initial in a circle, then the name (#23). */
export function PersonChip({
  name,
  onRemove,
}: {
  name: string;
  onRemove?: (() => void) | undefined;
}) {
  return (
    <span className="inline-flex h-6 max-w-48 items-center gap-1 rounded-full bg-bg-subtle pr-2 pl-0.5 text-[12px]">
      <span
        aria-hidden
        className="grid size-5 shrink-0 place-items-center rounded-full bg-accent/15 text-[11px] font-semibold text-accent"
      >
        {initial(name)}
      </span>
      <span className="truncate">{name}</span>
      {onRemove && (
        <button
          type="button"
          aria-label={t("Remove {{name}}", { name })}
          className="-mr-1 rounded-sm opacity-60 hover:opacity-100"
          onClick={(event) => {
            event.stopPropagation();
            onRemove();
          }}
        >
          <X className="size-3" />
        </button>
      )}
    </span>
  );
}

function PersonValue({
  property,
  selected,
  editable,
  onChange,
}: {
  property: PropertyRecord;
  selected: readonly string[];
  editable: boolean;
  onChange: (value: PropertyValue | undefined) => void;
}) {
  const members = useMembers();
  const [query, setQuery] = useState("");
  const field = useFieldPopover((open) => !open && setQuery(""));
  const chips = (remove: boolean) =>
    selected.map((id) => (
      <PersonChip
        key={id}
        name={members.name(id)}
        onRemove={
          remove
            ? () => {
                const rest = selected.filter((s) => s !== id);
                onChange(rest.length ? rest : undefined);
              }
            : undefined
        }
      />
    ));
  if (!editable)
    return <div className="flex min-h-7 flex-wrap items-center gap-1 px-1.5">{chips(false)}</div>;
  const wanted = fold(query.trim());
  const found = members.people.filter((p) => fold(p.name).includes(wanted));
  const toggle = (id: string) => {
    if (selected.includes(id)) {
      const rest = selected.filter((s) => s !== id);
      onChange(rest.length ? rest : undefined);
    } else {
      onChange(property.single ? [id] : [...selected, id]);
    }
  };
  return (
    <Popover {...field.root}>
      <PopoverTrigger asChild>
        <button
          ref={field.triggerRef}
          type="button"
          aria-label={t("{{name}}: {{value}}", {
            name: property.name,
            value: selected.map((id) => members.name(id)).join(", ") || t("empty"),
          })}
          className="flex min-h-7 w-full flex-wrap items-center gap-1 rounded-md px-1.5 py-0.5 text-left hover:bg-bg-hover"
        >
          {selected.length ? chips(false) : <span className="text-fg-faint">{t("Empty")}</span>}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-72" {...field.content}>
        <div className="flex flex-col gap-1">
          {selected.length > 0 && <div className="flex flex-wrap gap-1 pb-1">{chips(true)}</div>}
          <input
            aria-label={t("Search a person")}
            placeholder={t("Search a person…")}
            value={query}
            className="h-7 rounded-md border border-border bg-bg px-2 outline-none focus:border-accent"
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Enter" || !found[0]) return;
              event.preventDefault();
              toggle(found[0].id);
            }}
          />
          <ul
            aria-label={t("Workspace members")}
            className="flex max-h-64 flex-col overflow-y-auto"
          >
            {found.map((person) => (
              <li key={person.id}>
                <button
                  type="button"
                  role="menuitemcheckbox"
                  aria-checked={selected.includes(person.id)}
                  className="flex h-8 w-full items-center gap-2 rounded-md px-1.5 text-left hover:bg-bg-hover"
                  onClick={() => toggle(person.id)}
                >
                  <PersonChip name={person.name} />
                  {selected.includes(person.id) && (
                    <span aria-hidden className="ml-auto text-accent">
                      ✓
                    </span>
                  )}
                </button>
              </li>
            ))}
            {members.loaded && found.length === 0 && (
              <li className="px-1.5 py-1 text-fg-faint">{t("No member found")}</li>
            )}
          </ul>
        </div>
      </PopoverContent>
    </Popover>
  );
}

function TextValue({
  type,
  name,
  value,
  editable,
  onChange,
}: {
  type: "text" | "url" | "email";
  name: string;
  value: string;
  editable: boolean;
  onChange: (value: PropertyValue | undefined) => void;
}) {
  const [draft, setDraft] = useState(value);
  const cancelled = useRef(false);
  useEffect(() => setDraft(value), [value]);
  // Only web, mail and phone addresses become links; any other value stays plain text.
  const href = type === "url" && value ? safeLinkHref(value) : null;
  if (!editable) {
    if (href) {
      return (
        <a
          href={href}
          target="_blank"
          rel="noreferrer"
          className="flex h-7 items-center px-1.5 text-accent hover:underline"
        >
          <span className="truncate">{value}</span>
        </a>
      );
    }
    return <span className="block px-1.5 py-1 whitespace-pre-wrap">{value}</span>;
  }
  const commit = () => {
    const next = draft.trim();
    if (next !== value) onChange(next === "" ? undefined : next);
  };
  return (
    <div className="flex items-center">
      <input
        aria-label={name}
        type={type === "text" ? "text" : type}
        value={draft}
        maxLength={MAX_TEXT_VALUE}
        placeholder={t("Empty")}
        className={cn(
          fieldClass,
          "placeholder:text-fg-faint",
          type === "url" && value && "text-accent",
        )}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={() => {
          if (!cancelled.current) commit();
          cancelled.current = false;
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") event.currentTarget.blur();
          if (event.key === "Escape") {
            // Leaving the field saves what `draft` still holds at that time (#912).
            cancelled.current = true;
            setDraft(value);
            event.currentTarget.blur();
          }
        }}
      />
      {href && (
        <a
          href={href}
          target="_blank"
          rel="noreferrer"
          title={t("Open the link")}
          aria-label={t("Open the link")}
          className="grid size-7 shrink-0 place-items-center rounded-md text-fg-faint hover:bg-bg-hover hover:text-fg"
        >
          <ExternalLink className="size-3.5" />
        </a>
      )}
    </div>
  );
}

function NumberValue({
  name,
  value,
  format,
  editable,
  onChange,
}: {
  name: string;
  value: number | undefined;
  format: NumberFormat;
  editable: boolean;
  onChange: (value: PropertyValue | undefined) => void;
}) {
  const shown = value === undefined ? "" : editedNumber(value);
  const [draft, setDraft] = useState(shown);
  // Formatted ("450,00 €") until edited, where the plain number is typed.
  const [focused, setFocused] = useState(false);
  const cancelled = useRef(false);
  useEffect(() => setDraft(shown), [shown]);
  const formatted = value === undefined ? "" : formatNumber(value, format);
  if (!editable) {
    return <span className="flex h-7 items-center px-1.5">{formatted}</span>;
  }
  const commit = () => {
    // The field shows 10 decimals at most: unchanged, it does not round the value (#913).
    if (draft === shown) return;
    const n = parseTyped(draft);
    if (n === null) {
      if (value !== undefined) onChange(undefined);
    } else if (Number.isNaN(n)) setDraft(shown);
    else if (n !== value) onChange(n);
    else setDraft(shown);
  };
  return (
    <input
      aria-label={name}
      inputMode="decimal"
      value={focused ? draft : formatted}
      placeholder={t("Empty")}
      className={cn(fieldClass, "placeholder:text-fg-faint")}
      onChange={(event) => setDraft(event.target.value)}
      onFocus={() => setFocused(true)}
      onBlur={() => {
        setFocused(false);
        if (!cancelled.current) commit();
        cancelled.current = false;
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter") event.currentTarget.blur();
        if (event.key === "Escape") {
          cancelled.current = true;
          setDraft(shown);
          event.currentTarget.blur();
        }
      }}
    />
  );
}

// The fields read and write the zone in which times are shown (#1206).
function shownDateTime(value: string): string {
  if (!value.includes("T")) return `${value}T09:00`;
  return zonedMinute(new Date(value.replace("Z", ":00Z")), currentFormats().timeZone);
}

function dayOfValue(value: string): string {
  return value.includes("T") ? shownDateTime(value).slice(0, 10) : value;
}

function fromInput(text: string, withTime: boolean): string | null {
  if (!withTime) return parseDateValue(text) ? text : null;
  const time = zonedInstant(text, currentFormats().timeZone);
  return time === null ? null : utcMinute(new Date(time));
}

function convert(value: string | undefined, withTime: boolean): string | undefined {
  if (value === undefined) return undefined;
  return (withTime ? fromInput(shownDateTime(value), true) : dayOfValue(value)) ?? undefined;
}

function DateValue({
  name,
  value,
  editable,
  onChange,
}: {
  name: string;
  value: DateRange | undefined;
  editable: boolean;
  onChange: (value: PropertyValue | undefined) => void;
}) {
  const settings = useDateSettings();
  const id = useId();
  const field = useFieldPopover();
  const text = value ? formatDateRange(value.start, value.end, settings) : null;
  if (!editable) return <span className="flex h-7 items-center px-1.5">{text}</span>;
  const withTime = value?.start.includes("T") ?? false;
  const today = localDay();
  return (
    <Popover {...field.root}>
      <PopoverTrigger asChild>
        <button
          ref={field.triggerRef}
          type="button"
          aria-label={t("{{name}}: {{value}}", { name, value: text ?? t("empty") })}
          className={cn(fieldClass, "text-left", !text && "text-fg-faint")}
        >
          {text ?? t("Empty")}
        </button>
      </PopoverTrigger>
      <PopoverContent className="flex w-72 flex-col gap-2 p-2" {...field.content}>
        <label className="flex items-center gap-2" htmlFor={`${id}-start`}>
          <span className="w-12 text-fg-muted">{value?.end ? t("Start") : t("Date")}</span>
          <DateInput
            id={`${id}-start`}
            withTime={withTime}
            className="h-7 flex-1 rounded-md border border-border bg-bg px-1.5"
            value={value ? (withTime ? shownDateTime(value.start) : dayOfValue(value.start)) : ""}
            onCommit={(typed) => {
              const start = fromInput(typed, withTime);
              if (start) onChange(value?.end ? { start, end: value.end } : { start });
            }}
          />
        </label>
        {value?.end && (
          <label className="flex items-center gap-2" htmlFor={`${id}-end`}>
            <span className="w-12 text-fg-muted">{t("End")}</span>
            <DateInput
              id={`${id}-end`}
              withTime={withTime}
              className="h-7 flex-1 rounded-md border border-border bg-bg px-1.5"
              value={withTime ? shownDateTime(value.end) : dayOfValue(value.end)}
              onCommit={(typed) => {
                const end = fromInput(typed, withTime);
                if (end) onChange({ start: value.start, end });
              }}
            />
          </label>
        )}
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={withTime}
            disabled={!value}
            onChange={(event) => {
              if (!value) return;
              const start = convert(value.start, event.target.checked) ?? value.start;
              const end = convert(value.end, event.target.checked);
              onChange(end ? { start, end } : { start });
            }}
          />
          {t("Time")}
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={Boolean(value?.end)}
            disabled={!value}
            onChange={(event) => {
              if (!value) return;
              onChange(
                event.target.checked
                  ? { start: value.start, end: value.start }
                  : { start: value.start },
              );
            }}
          />
          {t("End date")}
        </label>
        <div className="flex justify-between border-t border-border pt-2">
          <button
            type="button"
            className="rounded-md px-1.5 py-0.5 text-fg-muted hover:bg-bg-hover hover:text-fg"
            onClick={() => onChange({ start: today })}
          >
            {t("Today")}
          </button>
          <button
            type="button"
            className="rounded-md px-1.5 py-0.5 text-fg-muted hover:bg-bg-hover hover:text-fg"
            onClick={() => onChange(undefined)}
          >
            {t("Clear")}
          </button>
        </div>
      </PopoverContent>
    </Popover>
  );
}

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** The field before or after `from` in the page, for Tab out of a picker (#317). */
function neighbour(from: HTMLElement, back: boolean): HTMLElement | null {
  const all = Array.from(document.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
    (el) => el.offsetParent !== null && !el.closest("[data-radix-popper-content-wrapper]"),
  );
  const at = all.indexOf(from);
  if (at < 0) return null;
  return all[back ? at - 1 : at + 1] ?? null;
}

/**
 * Keyboard of a value picker (select, person, date): the picker opens below its field, out
 * of the page's order, so Tab and Shift+Tab close it and go to the next or previous field,
 * and the arrows move between its choices (#317).
 */
function useFieldPopover(onOpenChange?: (open: boolean) => void) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const leaving = useRef<"next" | "back" | null>(null);
  const change = (next: boolean) => {
    setOpen(next);
    onOpenChange?.(next);
  };
  return {
    root: { open, onOpenChange: change },
    triggerRef,
    content: {
      onKeyDown: (event: ReactKeyboardEvent<HTMLDivElement>) => {
        if (event.key === "Tab") {
          event.preventDefault();
          leaving.current = event.shiftKey ? "back" : "next";
          change(false);
          return;
        }
        if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
        const target = event.target as HTMLElement;
        if (target.tagName !== "BUTTON" && target.tagName !== "INPUT") return;
        if (target.tagName === "INPUT" && (target as HTMLInputElement).type !== "text") return;
        const items = Array.from(
          event.currentTarget.querySelectorAll<HTMLElement>(
            'input[type="text"], input:not([type]), button:not([disabled])',
          ),
        );
        const at = items.indexOf(target);
        const next = items[at + (event.key === "ArrowDown" ? 1 : -1)];
        if (next) {
          event.preventDefault();
          next.focus();
        }
      },
      // A field that cancels its own change on Escape keeps the picker open (#392).
      onEscapeKeyDown: (event: KeyboardEvent) => {
        if (event.target instanceof HTMLElement && event.target.closest("[data-escape-cancels]")) {
          event.preventDefault();
        }
      },
      onCloseAutoFocus: (event: Event) => {
        const direction = leaving.current;
        leaving.current = null;
        const trigger = triggerRef.current;
        if (!direction || !trigger) return;
        const target = neighbour(trigger, direction === "back");
        if (!target) return;
        event.preventDefault();
        target.focus();
      },
    },
  };
}

function OptionChip({
  option,
  onRemove,
}: {
  option: OptionRecord;
  onRemove?: (() => void) | undefined;
}) {
  return (
    <span
      className="inline-flex h-6 max-w-48 items-center gap-1 rounded-md px-2 text-[12px] font-medium"
      style={tagStyle(option.color)}
    >
      <span className="truncate">{option.name}</span>
      {onRemove && (
        <button
          type="button"
          aria-label={t("Remove {{name}}", { name: option.name })}
          className="-mr-1 rounded-sm opacity-60 hover:opacity-100"
          onClick={(event) => {
            event.stopPropagation();
            onRemove();
          }}
        >
          <X className="size-3" />
        </button>
      )}
    </span>
  );
}

function SelectValue({
  doc,
  property,
  selected,
  editable,
  onChange,
}: {
  doc: Y.Doc;
  property: PropertyRecord;
  selected: readonly string[];
  editable: boolean;
  onChange: (value: PropertyValue | undefined) => void;
}) {
  const multi = property.type === "multiSelect";
  const chosen = property.options.filter((o) => selected.includes(o.id));
  const chips = (remove: boolean) =>
    chosen.map((option) => (
      <OptionChip
        key={option.id}
        option={option}
        onRemove={
          remove
            ? () => {
                const rest = selected.filter((id) => id !== option.id);
                onChange(multi ? (rest.length ? rest : undefined) : undefined);
              }
            : undefined
        }
      />
    ));
  const field = useFieldPopover();
  if (!editable)
    return <div className="flex min-h-7 flex-wrap items-center gap-1 px-1.5">{chips(false)}</div>;
  return (
    <Popover {...field.root}>
      <PopoverTrigger asChild>
        <button
          ref={field.triggerRef}
          type="button"
          aria-label={t("{{name}}: {{value}}", {
            name: property.name,
            value: chosen.map((o) => o.name).join(", ") || t("empty"),
          })}
          className="flex min-h-7 w-full flex-wrap items-center gap-1 rounded-md px-1.5 py-0.5 text-left hover:bg-bg-hover"
        >
          {chosen.length ? chips(false) : <span className="text-fg-faint">{t("Empty")}</span>}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-72" {...field.content}>
        <OptionPicker doc={doc} property={property} selected={selected} onChange={onChange} />
      </PopoverContent>
    </Popover>
  );
}

function OptionPicker({
  doc,
  property,
  selected,
  onChange,
}: {
  doc: Y.Doc;
  property: PropertyRecord;
  selected: readonly string[];
  onChange: (value: PropertyValue | undefined) => void;
}) {
  const multi = property.type === "multiSelect";
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const search = useRef<HTMLInputElement>(null);
  const usage = useOptionUsage(doc, property.id);
  const found = matchingOptions(property.options, query);
  const name = creatableName(property.options, query);

  // Picking or creating an option clears the search and keeps the focus in it (#388).
  const pick = (id: string) => {
    const next = pickOption(selected, id, multi);
    setQuery(next.query);
    onChange(next.value);
    search.current?.focus();
  };
  const create = (optionName: string) => {
    const id = addOption(doc, property.id, optionName);
    setQuery("");
    // `setPropertyValue` reads the definitions from the document: the option exists.
    if (multi) onChange([...selected.filter((s) => s !== id), id]);
    else onChange(id);
    search.current?.focus();
  };

  return (
    <div className="flex flex-col gap-1">
      <input
        ref={search}
        aria-label={t("Search or create an option")}
        placeholder={t("Search or create an option…")}
        value={query}
        maxLength={MAX_PROPERTY_NAME}
        className="h-7 rounded-md border border-border bg-bg px-2 outline-none focus:border-accent"
        onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== "Enter") return;
          event.preventDefault();
          const choice = enterChoice(property.options, query);
          if (choice?.kind === "pick") pick(choice.id);
          else if (choice?.kind === "create") create(choice.name);
        }}
      />
      <ul aria-label={t("Options")} className="flex max-h-64 flex-col overflow-y-auto">
        {found.map((option) => (
          <li key={option.id} className="flex flex-col">
            <div className="flex items-center gap-1">
              <button
                type="button"
                role="menuitemcheckbox"
                aria-checked={selected.includes(option.id)}
                className="flex h-7 flex-1 items-center gap-2 rounded-md px-1.5 text-left hover:bg-bg-hover"
                onClick={() => pick(option.id)}
              >
                <span className="w-4 text-accent">{selected.includes(option.id) ? "✓" : ""}</span>
                <OptionChip option={option} />
                <span
                  className="ml-auto pl-1 text-[11px] text-fg-faint tabular-nums"
                  title={t("Used by {{count}} pages", { count: usage.get(option.id) ?? 0 })}
                >
                  {usage.get(option.id) ?? 0}
                </span>
              </button>
              <button
                type="button"
                aria-label={t("Edit {{name}}", { name: option.name })}
                className="grid size-7 place-items-center rounded-md text-fg-faint hover:bg-bg-hover hover:text-fg"
                onClick={() => setEditing(editing === option.id ? null : option.id)}
              >
                <ChevronDown className="size-3.5" />
              </button>
            </div>
            {editing === option.id && (
              <OptionNameField
                key={option.name}
                doc={doc}
                propertyId={property.id}
                option={option}
              />
            )}
            {editing === option.id && (
              <OptionSettings
                doc={doc}
                propertyId={property.id}
                option={option}
                count={usage.get(option.id) ?? 0}
              />
            )}
          </li>
        ))}
        {name !== null && (
          <li>
            <button
              type="button"
              className="flex h-7 w-full items-center gap-2 rounded-md px-1.5 text-left hover:bg-bg-hover"
              onClick={() => create(name)}
            >
              <Plus className="size-3.5" />
              {t("Create “{{name}}”", { name })}
            </button>
          </li>
        )}
      </ul>
    </div>
  );
}

/** Pages that have each choice, kept up to date as values change (#392). */
function useOptionUsage(doc: Y.Doc, propertyId: string): ReadonlyMap<string, number> {
  const [usage, setUsage] = useState(() => optionUsage(doc, propertyId));
  useEffect(() => {
    const pages = pagesOf(doc);
    const refresh = () => setUsage(optionUsage(doc, propertyId));
    refresh();
    pages.observeDeep(refresh);
    return () => pages.unobserveDeep(refresh);
  }, [doc, propertyId]);
  return usage;
}

/** Colour of a choice, and its removal: confirmed when pages use it (#917). */
export function OptionSettings({
  doc,
  propertyId,
  option,
  count,
}: {
  doc: Y.Doc;
  propertyId: string;
  option: OptionRecord;
  /** Pages that have this choice. */
  count: number;
}) {
  const [confirm, setConfirm] = useState(false);
  const remove = () => deleteOption(doc, propertyId, option.id);
  if (confirm) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-1 px-1.5 pb-1 text-[12px]">
        <span className="min-w-0 flex-1 basis-full">
          {t("Delete “{{name}}” and clear it on {{uses}}?", {
            name: option.name,
            uses: count === 1 ? t("1 page") : t("{{count}} pages", { count }),
          })}
        </span>
        <button
          type="button"
          className="rounded-md bg-danger/10 px-1.5 py-0.5 text-danger hover:bg-danger/20"
          onClick={remove}
        >
          {t("Yes, delete")}
        </button>
        <button
          type="button"
          className="rounded-md px-1.5 py-0.5 text-fg-muted hover:bg-bg-hover"
          onClick={() => setConfirm(false)}
        >
          {t("Cancel")}
        </button>
      </div>
    );
  }
  return (
    <div className="flex items-center justify-between gap-2 px-1.5 pb-1">
      <ColorPicker
        value={option.color}
        onChange={(color) => setOptionColor(doc, propertyId, option.id, color)}
      />
      <button
        type="button"
        aria-label={t("Delete the option {{name}}", { name: option.name })}
        title={t("Delete the option (on all pages)")}
        className="grid size-7 place-items-center rounded-md text-danger hover:bg-danger/10"
        onClick={() => (count === 0 ? remove() : setConfirm(true))}
      >
        <Trash2 className="size-3.5" />
      </button>
    </div>
  );
}

/** The name of a choice, renamed on Enter or when leaving the field; Escape cancels (#392). */
export function OptionNameField({
  doc,
  propertyId,
  option,
}: {
  doc: Y.Doc;
  propertyId: string;
  option: OptionRecord;
}) {
  const [name, setName] = useState(option.name);
  const [error, setError] = useState<string | null>(null);
  const [aside, setAside] = useState<string | null>(null);
  const typed = useRef(false);
  useEffect(() => {
    if (aside === null) return;
    const timer = setTimeout(() => setAside(null), 2500);
    return () => clearTimeout(timer);
  }, [aside]);
  const save = () => {
    const result = renameOption(doc, propertyId, option.id, name);
    if (result === "empty") {
      setError(t("An option needs a name"));
    } else if (result === "taken") {
      setError(t("An option named “{{name}}” already exists", { name: name.trim() }));
    } else {
      setError(null);
      if (result === "unchanged" && typed.current) setAside("Audacieux.");
    }
    typed.current = false;
  };
  return (
    <div className="flex flex-col gap-1 px-1.5 pb-1">
      <input
        aria-label={t("Name of the option")}
        data-escape-cancels
        value={name}
        maxLength={MAX_PROPERTY_NAME}
        aria-invalid={error !== null}
        className="h-7 rounded-md border border-border bg-bg px-2 outline-none focus:border-accent aria-invalid:border-danger"
        onChange={(event) => {
          setName(event.target.value);
          setError(null);
          typed.current = true;
        }}
        onBlur={save}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            save();
          } else if (event.key === "Escape") {
            // Cancels the renaming only: the picker stays open (see useFieldPopover).
            setName(option.name);
            setError(null);
            typed.current = false;
          }
        }}
      />
      {error && (
        <p role="alert" className="text-[12px] text-danger">
          {error}
        </p>
      )}
      {aside && <p className="text-[12px] text-fg-muted italic">{aside}</p>}
    </div>
  );
}

export function AddProperty({
  doc,
  properties,
  shown,
  onAdd,
  label = t("Add a property"),
  create: createIn = createProperty,
  workspace,
  usage,
  rollups = false,
}: {
  doc: Y.Doc;
  properties: PropertySnapshot;
  shown: ReadonlySet<string>;
  onAdd: (id: string) => void;
  label?: string;
  /** How the property is created (a database column is always shown). */
  create?: (doc: Y.Doc, name: string, type: KnownPropertyType) => string;
  /** Workspace properties offered as columns (same id: their values follow moves, #4). */
  workspace?: { properties: readonly PropertyRecord[]; onPick: (id: string) => void };
  /** Uses of each property: the most used come first. */
  usage?: ReadonlyMap<string, number> | undefined;
  /** A database: rollups can be added (ADR 0055). */
  rollups?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [type, setType] = useState<KnownPropertyType>("text");
  const [error, setError] = useState<string | null>(null);
  const [rollupFor, setRollupFor] = useState<string | null>(null);
  const rollupProperty = rollupFor ? readProperties(doc).get(rollupFor) : undefined;
  const wanted = fold(query.trim());
  const existing = properties.properties
    .filter((p) => !shown.has(p.id) && fold(p.name).includes(wanted))
    .sort((a, b) => (usage ? (usage.get(b.id) ?? 0) - (usage.get(a.id) ?? 0) : 0));
  const fromWorkspace = (workspace?.properties ?? []).filter((p) => fold(p.name).includes(wanted));
  const name = cleanPropertyName(query);
  const create = () => {
    try {
      const same = properties.byName(name);
      if (same && same.type !== type) {
        setError(
          t("“{{name}}” already exists ({{type}})", {
            name: same.name,
            type: isKnownPropertyType(same.type)
              ? PROPERTY_TYPE_LABEL[same.type].toLowerCase()
              : same.type,
          }),
        );
        return;
      }
      const id = createIn(doc, name, type);
      onAdd(id);
      // A rollup is set up right away (ADR 0055).
      if (type === "rollup") setRollupFor(id);
      setQuery("");
      setError(null);
      setOpen(false);
    } catch (e) {
      // The workspace's limits, in the reader's language; anything else is not theirs to read.
      setError(
        e instanceof Error && e.message === "too many properties"
          ? t("{{max}} properties at most.", { max: MAX_PROPERTIES })
          : t("The property could not be created."),
      );
    }
  };
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="inline-flex h-6 items-center gap-1 rounded-md px-1.5 text-[12px] text-fg-faint hover:bg-bg-hover hover:text-fg"
        >
          <Plus className="size-3.5" />
          {label}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-72">
        <div className="flex flex-col gap-1">
          <input
            aria-label={t("Property name")}
            placeholder={t("Property name…")}
            value={query}
            maxLength={MAX_PROPERTY_NAME}
            className="h-7 rounded-md border border-border bg-bg px-2 outline-none focus:border-accent"
            onChange={(event) => {
              setQuery(event.target.value);
              setError(null);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" && name) {
                event.preventDefault();
                create();
              }
            }}
          />
          {existing.length > 0 && (
            <ul
              aria-label={t("Workspace properties")}
              className="flex max-h-48 flex-col overflow-y-auto"
            >
              {existing.map((property) => (
                <li key={property.id}>
                  <button
                    type="button"
                    className="flex h-7 w-full items-center gap-2 rounded-md px-1.5 text-left hover:bg-bg-hover"
                    onClick={() => {
                      onAdd(property.id);
                      setOpen(false);
                      setQuery("");
                    }}
                  >
                    <TypeIcon type={property.type} className="text-fg-faint" />
                    <span className="truncate">{property.name}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {workspace && fromWorkspace.length > 0 && (
            <ul
              aria-label={t("Workspace properties to take")}
              className="flex max-h-48 flex-col overflow-y-auto border-t border-border pt-1"
            >
              <li className="px-1.5 text-[12px] text-fg-faint">{t("Workspace properties")}</li>
              {fromWorkspace.map((property) => (
                <li key={property.id}>
                  <button
                    type="button"
                    className="flex h-7 w-full items-center gap-2 rounded-md px-1.5 text-left hover:bg-bg-hover"
                    onClick={() => {
                      workspace.onPick(property.id);
                      setOpen(false);
                      setQuery("");
                    }}
                  >
                    <TypeIcon type={property.type} className="text-fg-faint" />
                    <span className="truncate">{property.name}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {name && (
            <div className="flex flex-col gap-1 border-t border-border pt-1">
              <div className="text-[12px] text-fg-faint">
                {t("New property “{{name}}”", { name })}
              </div>
              <div className="grid grid-cols-2 gap-0.5" role="radiogroup" aria-label={t("Type")}>
                {/* A reverse relation is shown from its relation (ADR 0054), not created. */}
                {PROPERTY_TYPES.filter(
                  (t) => t !== "reverseRelation" && (t !== "rollup" || rollups),
                ).map((t) => (
                  // biome-ignore lint/a11y/useSemanticElements: compact type picker.
                  <button
                    key={t}
                    type="button"
                    role="radio"
                    aria-checked={type === t}
                    className={cn(
                      "flex h-7 items-center gap-1.5 rounded-md px-1.5 text-left hover:bg-bg-hover",
                      type === t && "bg-accent/10 text-accent",
                    )}
                    onClick={() => setType(t)}
                  >
                    <TypeIcon type={t} />
                    <span className="truncate">{PROPERTY_TYPE_LABEL[t]}</span>
                  </button>
                ))}
              </div>
              <button
                type="button"
                className="h-7 rounded-md bg-accent px-2 text-accent-fg hover:opacity-90"
                onClick={create}
              >
                {t("Create")}
              </button>
              {error && <p className="text-[12px] text-danger">{error}</p>}
            </div>
          )}
        </div>
      </PopoverContent>
      {rollupProperty && (
        <RollupDialog
          doc={doc}
          property={rollupProperty}
          columns={properties}
          onClose={() => setRollupFor(null)}
        />
      )}
    </Popover>
  );
}

/** A value shown read-only, compact (cards of list, board, gallery and calendar views). */
export function ValueDisplay({
  property,
  value,
}: {
  property: PropertyRecord;
  value: PropertyValue | undefined;
}) {
  const settings = useDateSettings();
  const members = useMembers();
  const titles = usePageTitles();
  if (value === undefined || value === "") return null;
  switch (columnValueType(property)) {
    case "checkbox":
      return value === true ? (
        <span className="inline-flex items-center gap-1 text-fg-muted">
          <CheckSquare className="size-3.5" />
          {property.name}
        </span>
      ) : null;
    case "number":
      return typeof value === "number" ? (
        <span>{formatNumber(value, property.numberFormat)}</span>
      ) : null;
    case "date": {
      const range = value as DateRange;
      return typeof range === "object" && typeof range.start === "string" ? (
        <span className="text-fg-muted">{formatDateRange(range.start, range.end, settings)}</span>
      ) : null;
    }
    case "select":
    case "multiSelect": {
      const ids = typeof value === "string" ? [value] : Array.isArray(value) ? value : [];
      const options = ids
        .map((id) => property.options.find((o) => o.id === id))
        .filter((o): o is OptionRecord => o !== undefined);
      return options.length > 0 ? (
        <span className="inline-flex flex-wrap gap-1">
          {options.map((o) => (
            <OptionChip key={o.id} option={o} />
          ))}
        </span>
      ) : null;
    }
    case "files":
      return Array.isArray(value) && value.length > 0 ? (
        <FilesDisplay items={value as readonly FileValue[]} />
      ) : null;
    case "person":
      return Array.isArray(value) && value.length > 0 ? (
        <span className="inline-flex flex-wrap gap-1">
          {value.map((id: string) => (
            <PersonChip key={id} name={members.name(id)} />
          ))}
        </span>
      ) : null;
    case "relation": {
      const ids = Array.isArray(value) ? (value as string[]).filter((id) => titles(id)) : [];
      return ids.length > 0 ? (
        <span className="inline-flex flex-wrap gap-1">
          {ids.map((id) => (
            <RelationChip key={id} id={id} title={titles(id)} />
          ))}
        </span>
      ) : null;
    }
    default:
      return typeof value === "string" ? (
        <span className="line-clamp-2 break-words">{value}</span>
      ) : null;
  }
}
