/**
 * List of tree items (content of a folder, pages of a tag).
 *
 * It is the first table "view": database views (ADR 0007) will take up its shape
 * (columns, clickable row, tag chips).
 */

import { IconGlyph } from "@trameo/editor";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { cn } from "@trameo/ui";
import {
  CREATED_COLUMN,
  DEFAULT_LIST_COLUMNS,
  KIND_COLUMN,
  type PageRecord,
  type PropertySnapshot,
  TAGS_COLUMN,
  type TagSnapshot,
  TITLE_COLUMN,
  type TreeSnapshot,
  type ViewSort,
} from "@trameo/workspace";
import {
  ArrowDown,
  ArrowUp,
  FileText,
  Folder,
  FolderOpen,
  PenTool,
  Puzzle,
  Table2,
} from "lucide-react";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { ValueDisplay } from "./properties.tsx";
import { TagChip } from "./tags.tsx";
import { itemKindLabel, pageLabel } from "./workspace.tsx";

const dateFormat = {
  format: (date: Date | number) =>
    dateTimeFormat(currentFormats(), { dateStyle: "medium" }).format(date),
};

export function ItemIcon({
  item,
  open = false,
  className,
}: {
  item: Pick<PageRecord, "kind" | "icon">;
  open?: boolean;
  className?: string;
}) {
  if (item.icon) {
    return (
      <span
        aria-hidden
        className={cn(
          "grid size-4 shrink-0 place-items-center text-[13px] leading-none",
          className,
        )}
      >
        <IconGlyph icon={item.icon} size={15} />
      </span>
    );
  }
  const Icon =
    item.kind === "folder"
      ? open
        ? FolderOpen
        : Folder
      : item.kind === "page"
        ? FileText
        : item.kind === "database"
          ? Table2
          : item.kind === "whiteboard"
            ? PenTool
            : Puzzle;
  return <Icon aria-hidden className={cn("size-4 shrink-0", className)} />;
}

/** Header of a column, which sorts the list when it can (asc, desc, tree order). */
function ColumnHeader({
  id,
  name,
  sort,
  onSort,
  className,
}: {
  id: string;
  name: string;
  sort: ViewSort | null;
  onSort: ((sort: ViewSort | null) => void) | undefined;
  className?: string | undefined;
}) {
  const direction = sort?.property === id ? sort.direction : null;
  return (
    <th
      scope="col"
      aria-sort={
        direction === "asc" ? "ascending" : direction === "desc" ? "descending" : undefined
      }
      className={cn("py-1.5 pr-3 font-medium", className)}
    >
      {onSort ? (
        <button
          type="button"
          className="inline-flex items-center gap-1 rounded hover:text-fg"
          title={t("Sort")}
          onClick={() =>
            onSort(
              direction === null
                ? { property: id, direction: "asc" }
                : direction === "asc"
                  ? { property: id, direction: "desc" }
                  : null,
            )
          }
        >
          {name}
          {direction === "asc" ? (
            <ArrowUp className="size-3" aria-hidden />
          ) : direction === "desc" ? (
            <ArrowDown className="size-3" aria-hidden />
          ) : null}
        </button>
      ) : (
        name
      )}
    </th>
  );
}

const BUILT_IN_NAMES: Record<string, string> = {
  get [KIND_COLUMN]() {
    return t("Type");
  },
  get [TAGS_COLUMN]() {
    return t("Tags");
  },
  get [CREATED_COLUMN]() {
    return t("Created");
  },
};

/** Name of a column of a list view: a built-in one or a workspace property. */
export function listColumnName(id: string, properties: PropertySnapshot | null): string {
  return BUILT_IN_NAMES[id] ?? properties?.get(id)?.name ?? id;
}

export function ItemList({
  items,
  tree,
  tags,
  showLocation = false,
  label,
  columns = DEFAULT_LIST_COLUMNS,
  properties = null,
  sort = null,
  onSort,
}: {
  items: readonly PageRecord[];
  tree: TreeSnapshot;
  tags: TagSnapshot;
  /** Shows the path of each item (pages of a tag, coming from everywhere). */
  showLocation?: boolean;
  label: string;
  /** Columns after the title: built-in ones or workspace properties (#4). */
  columns?: readonly string[];
  properties?: PropertySnapshot | null;
  sort?: ViewSort | null;
  /** Given: the headers sort the list. */
  onSort?: ((sort: ViewSort | null) => void) | undefined;
}) {
  return (
    <div className="overflow-x-auto">
      <table aria-label={label} className="w-full min-w-[520px] border-collapse text-[13px]">
        <thead>
          <tr className="border-b border-border text-left text-[12px] text-fg-faint">
            <ColumnHeader id={TITLE_COLUMN} name="Titre" sort={sort} onSort={onSort} />
            {columns.map((id) => (
              <ColumnHeader
                key={id}
                id={id}
                name={listColumnName(id, properties)}
                sort={sort}
                onSort={onSort}
                className={id === KIND_COLUMN ? "w-24" : id === CREATED_COLUMN ? "w-28" : undefined}
              />
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((item) => {
            const location = showLocation
              ? tree
                  .ancestors(item.id)
                  .map((p) => pageLabel(p.title))
                  .join(" › ")
              : "";
            const values = properties ? properties.values(item.props, item) : null;
            return (
              <tr
                key={item.id}
                className="cursor-pointer border-b border-border hover:bg-bg-hover"
                onClick={() => navigateToPage(item.id)}
              >
                <td className="py-1.5 pr-3">
                  <button
                    type="button"
                    onClick={(event) => {
                      event.stopPropagation();
                      navigateToPage(item.id);
                    }}
                    className="flex min-w-0 items-center gap-2 text-left outline-none focus-visible:underline"
                  >
                    <ItemIcon item={item} className="text-fg-muted" />
                    <span className="min-w-0">
                      <span className={cn("block truncate", !item.title.trim() && "text-fg-faint")}>
                        {pageLabel(item.title)}
                      </span>
                      {location && (
                        <span className="block truncate text-[12px] text-fg-faint">{location}</span>
                      )}
                    </span>
                  </button>
                </td>
                {columns.map((id) => {
                  if (id === KIND_COLUMN) {
                    return (
                      <td key={id} className="py-1.5 pr-3 text-fg-muted">
                        {itemKindLabel(item.kind)}
                      </td>
                    );
                  }
                  if (id === TAGS_COLUMN) {
                    return (
                      <td key={id} className="py-1.5 pr-3">
                        <span className="flex flex-wrap gap-1">
                          {tags.resolve(item.tags).map((tag) => (
                            <TagChip key={tag.id} tag={tag} />
                          ))}
                        </span>
                      </td>
                    );
                  }
                  if (id === CREATED_COLUMN) {
                    return (
                      <td key={id} className="py-1.5 pr-3 text-fg-muted tabular-nums">
                        {item.createdAt ? dateFormat.format(new Date(item.createdAt)) : "—"}
                      </td>
                    );
                  }
                  const property = properties?.get(id);
                  return (
                    <td key={id} className="py-1.5 pr-3 text-fg-muted">
                      {property && values ? (
                        <ValueDisplay property={property} value={values.get(id)} />
                      ) : null}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
