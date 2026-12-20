/** Columns and filters of a folder's list (#4, ADR 0025); sort is set from the headers. */
import { Button, Popover, PopoverContent } from "@trameo/ui";
import {
  CREATED_COLUMN,
  KIND_COLUMN,
  type ListView,
  MAX_LIST_COLUMNS,
  type PropertySnapshot,
  setListView,
  TAGS_COLUMN,
  type TagSnapshot,
  TITLE_COLUMN,
  type ViewFilter,
} from "@trameo/workspace";
import { Columns3, Filter, Plus } from "lucide-react";
import type * as Y from "yjs";
import { type ColumnChoice, FilterRow, SettingButton } from "./DatabaseViewBar.tsx";
import { t } from "./i18n.ts";
import { listColumnName } from "./list-columns.ts";

/** Built-in columns a folder rule can test, as for collections. */
const FILTERABLE: readonly ColumnChoice[] = [
  {
    id: TAGS_COLUMN,
    get name() {
      return t("Tags");
    },
    type: "tags",
  },
  {
    id: CREATED_COLUMN,
    get name() {
      return t("Created");
    },
    type: "date",
  },
];

export function FolderListBar({
  doc,
  folderId,
  view,
  properties,
  tags,
}: {
  doc: Y.Doc;
  folderId: string;
  view: ListView;
  properties: PropertySnapshot;
  tags: TagSnapshot;
}) {
  const set = (next: Partial<ListView>) => setListView(doc, folderId, { ...view, ...next });
  const all = [KIND_COLUMN, TAGS_COLUMN, CREATED_COLUMN, ...properties.properties.map((p) => p.id)];
  const shown = new Set(view.columns);
  const setFilters = (filters: ViewFilter[]) => set({ filters });
  const tagChoices = tags.tags.map((t) => ({ id: t.id, name: t.name }));
  return (
    <div className="flex items-center gap-1" role="toolbar" aria-label={t("Folder display")}>
      <Popover>
        <SettingButton icon={Columns3} label={t("Columns")} />
        <PopoverContent className="flex max-h-80 w-60 flex-col overflow-y-auto p-1">
          <div className="px-1.5 py-1 text-[12px] text-fg-faint">{t("Shown columns")}</div>
          {all.map((id) => (
            <label
              key={id}
              className="flex h-7 items-center gap-2 rounded-md px-1.5 hover:bg-bg-hover"
            >
              <input
                type="checkbox"
                checked={shown.has(id)}
                disabled={!shown.has(id) && view.columns.length >= MAX_LIST_COLUMNS}
                onChange={(event) =>
                  set({
                    // A column comes back at its place among all the columns.
                    columns: event.target.checked
                      ? all.filter((c) => c === id || shown.has(c))
                      : view.columns.filter((c) => c !== id),
                  })
                }
              />
              <span className="truncate">{listColumnName(id, properties)}</span>
            </label>
          ))}
        </PopoverContent>
      </Popover>
      <Popover>
        <SettingButton icon={Filter} label={t("Filter")} count={view.filters.length} />
        <PopoverContent className="flex w-auto max-w-[calc(100vw-2rem)] flex-col gap-1.5 p-2">
          <div className="text-[12px] text-fg-faint">
            {view.filters.length === 0
              ? t("No filter: all items are shown.")
              : t("Items that meet all these conditions:")}
          </div>
          {view.filters.map((filter, index) => (
            <FilterRow
              // biome-ignore lint/suspicious/noArrayIndexKey: filters have no id; their place is their identity
              key={index}
              filter={filter}
              columns={properties}
              extra={FILTERABLE}
              tags={tagChoices}
              onChange={(next) => setFilters(view.filters.map((f, i) => (i === index ? next : f)))}
              onRemove={() => setFilters(view.filters.filter((_, i) => i !== index))}
            />
          ))}
          <Button
            size="sm"
            variant="ghost"
            className="justify-start"
            onClick={() =>
              setFilters([
                ...view.filters,
                tagChoices[0]
                  ? { property: TAGS_COLUMN, op: "contains", value: tagChoices[0].id }
                  : { property: TITLE_COLUMN, op: "contains" },
              ])
            }
          >
            <Plus className="size-3.5" />
            {t("Add a filter")}
          </Button>
        </PopoverContent>
      </Popover>
    </div>
  );
}
