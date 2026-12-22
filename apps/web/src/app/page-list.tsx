/**
 * Lists of pages in a page (#93), drawn live for the editor's block: child pages, pages by
 * tag or property, recent changes (from the tree held here), open tasks (asked to the
 * server). The settings are in the block, changed from the gear of its header.
 */
import { useQuery } from "@tanstack/react-query";
import { IconGlyph, type PageListAttrs, type PageListProps } from "@trameo/editor";
import { collator, currentFormats, dateTimeFormat } from "@trameo/i18n";
import { Button, Popover, PopoverContent, PopoverTrigger } from "@trameo/ui";
import {
  clampListLimit,
  isPageListKind,
  LIST_PROPERTY_TYPES,
  listedPages,
  type PageListKind,
  type PageRecord,
  TAGS_FILTER,
  type TreeSnapshot,
} from "@trameo/workspace";
import {
  Clock,
  FileStack,
  FileText,
  ListChecks,
  type LucideIcon,
  Settings2,
  Tags,
} from "lucide-react";
import { type MouseEvent, type ReactNode, useId, useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { navigateToPage, pagePath } from "./navigation.ts";
import { useMembers } from "./people.ts";
import { pathOf } from "./search-results.ts";
import { openPageInNewTab } from "./tabs.tsx";
import { useWorkspace } from "./workspace.tsx";

const ICON: Record<PageListKind, LucideIcon> = {
  children: FileStack,
  tagged: Tags,
  recent: Clock,
  tasks: ListChecks,
};
const LIMITS = [5, 10, 20, 50];
/** How often the open tasks are asked again while shown. */
const TASKS_REFRESH = 60_000;

function kindOf(attrs: PageListAttrs): PageListKind {
  return isPageListKind(attrs.list) ? attrs.list : "children";
}

function open(event: MouseEvent, id: string) {
  // A plain click opens here; with a modifier, the browser's own way (new tab).
  if (event.button !== 0 || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (event.ctrlKey || event.metaKey) openPageInNewTab(id);
  else navigateToPage(id);
}

function PageLink({ id, tree }: { id: string; tree: TreeSnapshot }) {
  const record = tree.get(id);
  return (
    <a
      href={pagePath(id)}
      onClick={(event) => open(event, id)}
      className="trameo-page-list-link"
      draggable={false}
    >
      {record?.icon ? (
        <IconGlyph icon={record.icon} size={14} />
      ) : (
        <FileText size={14} aria-hidden className="text-fg-faint" />
      )}
      <span>{pageLabel(record?.title ?? "")}</span>
    </a>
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
    <div className="flex items-center justify-between gap-3">
      <label htmlFor={id} className="text-fg-muted">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="h-7 max-w-52 rounded-md border border-border bg-bg px-1.5 outline-none focus:border-accent"
      >
        {children}
      </select>
    </div>
  );
}

/** Pages and folders whose title holds the query, to choose the parent of child pages. */
function ParentPicker({
  tree,
  here,
  value,
  onChange,
}: {
  tree: TreeSnapshot;
  here: string | null;
  value: string | null;
  onChange: (pageId: string | null) => void;
}) {
  const [query, setQuery] = useState("");
  const q = query.trim().toLocaleLowerCase();
  const found = q
    ? [...tree.pages.values()]
        .filter(
          (p) =>
            (p.kind === "page" || p.kind === "folder" || p.kind === "database") &&
            !p.isTemplate &&
            !tree.isInTrash(p.id) &&
            pageLabel(p.title).toLocaleLowerCase().includes(q),
        )
        .sort((a, b) => collator().compare(pageLabel(a.title), pageLabel(b.title)))
        .slice(0, 8)
    : [];
  const chosen = value && value !== here ? tree.get(value) : undefined;
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-fg-muted">{t("Pages under")}</span>
      <div className="flex flex-wrap gap-1.5">
        <Button
          size="sm"
          variant={chosen ? "ghost" : "secondary"}
          aria-pressed={!chosen}
          onClick={() => onChange(null)}
        >
          {t("This page")}
        </Button>
        {chosen && (
          <Button size="sm" variant="secondary" aria-pressed>
            {pageLabel(chosen.title)}
          </Button>
        )}
      </div>
      <input
        type="search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder={t("Another page or folder…")}
        aria-label={t("Search a page or a folder")}
        className="h-7 rounded-md border border-border bg-bg px-2 outline-none focus:border-accent"
      />
      {found.length > 0 && (
        <ul className="flex flex-col">
          {found.map((p) => (
            <li key={p.id}>
              <button
                type="button"
                className="w-full truncate rounded px-1.5 py-1 text-left hover:bg-bg-hover"
                onClick={() => {
                  onChange(p.id === here ? null : p.id);
                  setQuery("");
                }}
              >
                {pageLabel(p.title)}
                <span className="ml-2 text-[12px] text-fg-faint">{pathOf(tree, p.id)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Settings({
  kind,
  attrs,
  here,
  onChange,
}: {
  kind: PageListKind;
  attrs: PageListAttrs;
  here: string | null;
  onChange: (change: Partial<PageListAttrs>) => void;
}) {
  const { tree, tags, properties } = useWorkspace();
  const members = useMembers();
  const filterable = properties.properties.filter((p) =>
    (LIST_PROPERTY_TYPES as readonly string[]).includes(p.type),
  );
  const property = attrs.property === TAGS_FILTER ? null : properties.get(attrs.property ?? "");
  let values: readonly { id: string; name: string }[] = [];
  if (attrs.property === TAGS_FILTER) values = tags.tags.map((tag) => ({ ...tag }));
  else if (property?.type === "checkbox") {
    values = [
      { id: "true", name: t("Checked") },
      { id: "false", name: t("Not checked") },
    ];
  } else if (property?.type === "person") values = members.people;
  else if (property) values = property.options.map((o) => ({ id: o.id, name: o.name }));
  return (
    <div className="flex w-72 flex-col gap-2.5 text-[13px]">
      <Select
        label={t("List")}
        value={kind}
        onChange={(list) => onChange({ list, pageId: null, property: null, value: null })}
      >
        <option value="children">{t("Child pages")}</option>
        <option value="tagged">{t("Pages by tag or property")}</option>
        <option value="recent">{t("Recent changes")}</option>
        <option value="tasks">{t("Open tasks")}</option>
      </Select>
      {kind === "children" && (
        <ParentPicker
          tree={tree}
          here={here}
          value={attrs.pageId}
          onChange={(pageId) => onChange({ pageId })}
        />
      )}
      {kind === "tagged" && (
        <>
          <Select
            label={t("With")}
            value={attrs.property ?? ""}
            onChange={(id) => onChange({ property: id || null, value: null })}
          >
            <option value="">{t("Choose…")}</option>
            <option value={TAGS_FILTER}>{t("The tag")}</option>
            {filterable.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </Select>
          {attrs.property && (
            <Select
              label={attrs.property === TAGS_FILTER ? t("Tag") : t("Value")}
              value={attrs.value ?? ""}
              onChange={(value) => onChange({ value: value || null })}
            >
              <option value="">{t("Choose…")}</option>
              {values.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name}
                </option>
              ))}
            </Select>
          )}
        </>
      )}
      {kind === "tasks" && (
        <Select
          label={t("Pages")}
          value={attrs.pageId ? "below" : "all"}
          onChange={(where) => onChange({ pageId: where === "below" ? here : null })}
        >
          <option value="all">{t("The whole workspace")}</option>
          <option value="below">{t("This page and the pages under it")}</option>
        </Select>
      )}
      {(kind === "recent" || kind === "tasks") && (
        <Select
          label={t("Number shown")}
          value={String(attrs.limit)}
          onChange={(limit) => onChange({ limit: Number(limit) })}
        >
          {[...new Set([...LIMITS, attrs.limit])]
            .sort((a, b) => a - b)
            .map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
        </Select>
      )}
    </div>
  );
}

function title(
  kind: PageListKind,
  attrs: PageListAttrs,
  here: string | null,
  { tree, tags, properties }: Pick<ReturnType<typeof useWorkspace>, "tree" | "tags" | "properties">,
): string {
  switch (kind) {
    case "children": {
      const parent = attrs.pageId && attrs.pageId !== here ? tree.get(attrs.pageId) : undefined;
      return parent
        ? t("Pages under {{name}}", { name: pageLabel(parent.title) })
        : t("Child pages");
    }
    case "tagged": {
      if (attrs.property === TAGS_FILTER) {
        const tag = attrs.value ? tags.get(attrs.value) : undefined;
        return tag ? t("Pages tagged {{name}}", { name: tag.name }) : t("Pages by tag or property");
      }
      const property = attrs.property ? properties.get(attrs.property) : undefined;
      return property
        ? t("Pages by {{name}}", { name: property.name })
        : t("Pages by tag or property");
    }
    case "recent":
      return t("Recent changes");
    case "tasks":
      return t("Open tasks");
  }
}

function Pages({ pages, tree }: { pages: readonly PageRecord[]; tree: TreeSnapshot }) {
  if (pages.length === 0) return <p className="trameo-page-list-empty">{t("No page.")}</p>;
  return (
    <ul className="trameo-page-list-items">
      {pages.map((page) => (
        <li key={page.id} className="trameo-page-list-item">
          <PageLink id={page.id} tree={tree} />
        </li>
      ))}
    </ul>
  );
}

function OpenTasks({ attrs, tree }: { attrs: PageListAttrs; tree: TreeSnapshot }) {
  const { info } = useWorkspace();
  const limit = clampListLimit(attrs.limit);
  const tasks = useQuery({
    queryKey: ["open-tasks", info?.id ?? null, attrs.pageId, limit],
    enabled: info !== null,
    refetchInterval: TASKS_REFRESH,
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/workspaces/{workspace_id}/tasks", {
        params: {
          path: { workspace_id: info?.id ?? "" },
          query: { limit, ...(attrs.pageId ? { page_id: attrs.pageId } : {}) },
        },
      });
      if (error || !data) throw new Error("tasks unavailable");
      return data.tasks;
    },
  });
  if (!tasks.data) {
    return (
      <p className="trameo-page-list-empty">
        {tasks.isError ? t("The open tasks are shown when the server can be reached.") : "…"}
      </p>
    );
  }
  if (tasks.data.length === 0) {
    return (
      <p className="trameo-page-list-empty">
        {t("No open task.")}{" "}
        <span className="italic opacity-70">Profitez-en, ça ne durera pas.</span>
      </p>
    );
  }
  const formats = currentFormats();
  return (
    <ul className="trameo-page-list-items">
      {tasks.data.map((task, index) => (
        <li
          // biome-ignore lint/suspicious/noArrayIndexKey: a page may hold the same task twice.
          key={`${task.page_id}-${index}`}
          className="trameo-page-list-item trameo-page-list-task"
        >
          <span className="trameo-page-list-box" aria-hidden />
          <span className="min-w-0">
            {task.text}
            {task.due && (
              <span className="trameo-page-list-due">
                {dateTimeFormat(formats, { dateStyle: "medium", timeZone: "UTC" }).format(
                  new Date(`${task.due}T00:00:00Z`),
                )}
              </span>
            )}
          </span>
          <PageLink id={task.page_id} tree={tree} />
        </li>
      ))}
    </ul>
  );
}

/** The list block as the application draws it; `here` is the page holding it. */
export function PageList({ attrs, editable, onChange, here }: PageListProps) {
  const { tree, tags, properties } = useWorkspace();
  const kind = kindOf(attrs);
  const Icon = ICON[kind];
  const spec = {
    kind,
    pageId: attrs.pageId,
    property: attrs.property,
    value: attrs.value,
    limit: attrs.limit,
  };
  const heading = title(kind, attrs, here, { tree, tags, properties });
  return (
    <section className="trameo-page-list-box-inner" aria-label={heading}>
      <header className="trameo-page-list-head">
        <Icon size={14} aria-hidden />
        <span>{heading}</span>
        {editable && (
          <Popover>
            <PopoverTrigger asChild>
              <button
                type="button"
                className="trameo-page-list-settings"
                aria-label={t("Settings of the list")}
                title={t("Settings of the list")}
              >
                <Settings2 size={14} />
              </button>
            </PopoverTrigger>
            <PopoverContent align="end" className="p-3">
              <Settings kind={kind} attrs={attrs} here={here} onChange={onChange} />
            </PopoverContent>
          </Popover>
        )}
      </header>
      {kind === "tasks" ? (
        <OpenTasks attrs={attrs} tree={tree} />
      ) : kind === "tagged" && !(attrs.property && attrs.value) ? (
        <p className="trameo-page-list-empty">
          {editable
            ? t("Choose a tag or a property value in the settings of the list.")
            : t("No page.")}
        </p>
      ) : (
        <Pages pages={listedPages(spec, here ?? "", tree, properties, tags)} tree={tree} />
      )}
    </section>
  );
}
