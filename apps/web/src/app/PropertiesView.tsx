/**
 * "Workspace properties" (ADR 0017, slice 2): the vocabulary of the workspace, with the
 * number of pages carrying each property; rename, merge, delete.
 */
import { collator } from "@trameo/i18n";
import { Button, cn, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@trameo/ui";
import {
  deleteProperty,
  isKnownPropertyType,
  MAX_PROPERTY_NAME,
  mergeProperty,
  moveProperty,
  type PropertyRecord,
  propertyUsage,
  renameProperty,
  type TreeSnapshot,
} from "@trameo/workspace";
import {
  ArrowDown,
  ArrowUp,
  ChevronRight,
  Combine,
  GripVertical,
  MoreHorizontal,
  Pencil,
  Trash2,
} from "lucide-react";
import {
  type PointerEvent as ReactPointerEvent,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type * as Y from "yjs";
import { useDocumentTitle } from "./document-title.ts";
import { Header } from "./Header.tsx";
import { ItemIcon } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { PROPERTY_TYPE_LABEL, TypeIcon } from "./properties.tsx";
import { autoScrollStep, dropIndex, restingStreak, rowAt, stepIndex } from "./property-order.ts";
import { RetypeSub } from "./retype.tsx";
import { notify } from "./toasts.tsx";
import { pageLabel, useWorkspace } from "./workspace.tsx";

function typeLabel(type: string): string {
  return isKnownPropertyType(type) ? PROPERTY_TYPE_LABEL[type] : type;
}

function uses(count: number): string {
  return count === 0 ? t("No pages") : count === 1 ? t("1 page") : t("{{count}} pages", { count });
}

export function PropertiesView({ onExpand }: { onExpand?: (() => void) | undefined }) {
  const { doc, tree, properties, settled, canWrite } = useWorkspace();
  const usage = useMemo(() => propertyUsage(tree.pages.values()), [tree]);
  const [sort, setSort] = useState<"name" | "uses" | "order">("order");
  const [open, setOpen] = useState<string | null>(null);
  const editable = canWrite && doc !== null;
  // The order pages show (#395), the one the page opens in (#403): an editor moves a
  // property by its handle or its menu.
  const order = properties.properties.map((p) => p.id);
  const reorder = sort === "order" && editable;
  const move = (id: string, index: number | null) => {
    if (doc && index !== null) moveProperty(doc, id, index);
  };
  const listRef = useRef<HTMLUListElement>(null);
  const [dragged, setDragged] = useState<string | null>(null);
  const [dropAt, setDropAt] = useState<{ target: string; after: boolean } | null>(null);
  // Held near the top or bottom of the page, a dragged property scrolls the list (#405).
  const pointerY = useRef<number | null>(null);
  const resting = useRef<{ id: string; count: number } | null>(null);
  useEffect(() => {
    const list = listRef.current;
    const scroller = list?.closest<HTMLElement>("[data-tab-scroll]");
    if (!dragged || !list || !scroller) return;
    let frame = 0;
    const tick = () => {
      const y = pointerY.current;
      if (y !== null) {
        const box = scroller.getBoundingClientRect();
        const step = autoScrollStep(y, box.top, box.bottom);
        const before = scroller.scrollTop;
        if (step !== 0) scroller.scrollTop += step;
        if (scroller.scrollTop !== before) {
          const at = rowAt(list, y);
          if (at) setDropAt(at);
        }
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      pointerY.current = null;
    };
  }, [dragged]);
  const drag = (id: string) => ({
    onPointerDown: (event: ReactPointerEvent<HTMLElement>) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.currentTarget.setPointerCapture(event.pointerId);
      setDragged(id);
      setDropAt(null);
    },
    onPointerMove: (event: ReactPointerEvent<HTMLElement>) => {
      if (dragged !== id || !listRef.current) return;
      pointerY.current = event.clientY;
      const at = rowAt(listRef.current, event.clientY);
      if (at) setDropAt(at);
    },
    onPointerUp: () => {
      if (dragged === id && dropAt) {
        const index = dropIndex(order, id, dropAt.target, dropAt.after);
        move(id, index);
        resting.current = restingStreak(resting.current, id, index !== null);
        if (resting.current?.count === 3) {
          resting.current = null;
          notify(t("It was doing just fine where it was."));
        }
      }
      setDragged(null);
      setDropAt(null);
    },
    onPointerCancel: () => {
      setDragged(null);
      setDropAt(null);
    },
  });

  useDocumentTitle(t("Properties"));

  const list =
    sort === "order"
      ? [...properties.properties]
      : [...properties.properties].sort((a, b) =>
          sort === "uses"
            ? (usage.get(b.id) ?? 0) - (usage.get(a.id) ?? 0) || collator().compare(a.name, b.name)
            : collator().compare(a.name, b.name),
        );
  const unused = list.filter((p) => (usage.get(p.id) ?? 0) === 0).length;

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={[{ id: "properties", label: t("Properties") }]}
        synced={settled}
      />
      <main data-tab-scroll className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[760px] px-6 pt-16 pb-32 sm:px-12">
          <h1 className="mb-2 text-[32px] leading-tight font-semibold tracking-tight">
            {t("Workspace properties")}
          </h1>
          <p className="mb-6 text-fg-muted">
            {list.length === 0
              ? t("No property yet: add some from a page.")
              : `${
                  unused > 0
                    ? t("{{count}} properties, of which {{unused}} unused.", {
                        count: list.length,
                        unused,
                      })
                    : t("{{count}} properties.", { count: list.length })
                } ${t("Each page shows only the ones it carries.")}`}
          </p>
          {list.length > 0 && (
            <div className="mb-2 flex items-center gap-1 text-[12px] text-fg-muted">
              {t("Sort by")}
              {(["order", "name", "uses"] as const).map((key) => (
                <button
                  key={key}
                  type="button"
                  aria-pressed={sort === key}
                  onClick={() => setSort(key)}
                  className={cn(
                    "rounded-md px-1.5 py-0.5 hover:bg-bg-hover",
                    sort === key && "bg-bg-hover text-fg",
                  )}
                >
                  {key === "name" ? t("name") : key === "uses" ? t("use") : t("page order")}
                </button>
              ))}
            </div>
          )}
          {sort === "order" && list.length > 0 && (
            <p className="mb-2 text-[12px] text-fg-muted">
              {t("Pages show their properties in this order.")}
            </p>
          )}
          <ul
            ref={listRef}
            // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
            role="list"
            aria-label={t("Properties")}
            className="flex flex-col border-t border-border"
          >
            {list.map((property) => (
              <PropertyRow
                key={property.id}
                doc={doc}
                tree={tree}
                property={property}
                count={usage.get(property.id) ?? 0}
                others={list.filter((p) => p.id !== property.id && p.type === property.type)}
                editable={editable}
                open={open === property.id}
                onToggle={() => setOpen(open === property.id ? null : property.id)}
                reorder={
                  reorder
                    ? {
                        handle: drag(property.id),
                        dragged: dragged === property.id,
                        drop:
                          dropAt?.target === property.id && dragged !== property.id
                            ? dropAt.after
                              ? "after"
                              : "before"
                            : null,
                        up: stepIndex(order, property.id, -1),
                        down: stepIndex(order, property.id, 1),
                        onMove: (index) => move(property.id, index),
                      }
                    : undefined
                }
              />
            ))}
          </ul>
        </div>
      </main>
    </>
  );
}

function PropertyRow({
  doc,
  tree,
  property,
  count,
  others,
  editable,
  open: expanded,
  onToggle,
  reorder,
}: {
  doc: Y.Doc | null;
  tree: TreeSnapshot;
  property: PropertyRecord;
  count: number;
  others: readonly PropertyRecord[];
  editable: boolean;
  open: boolean;
  onToggle: () => void;
  /** In the order of the pages, for an editor (#395). */
  reorder?:
    | {
        handle: {
          onPointerDown: (event: ReactPointerEvent<HTMLElement>) => void;
          onPointerMove: (event: ReactPointerEvent<HTMLElement>) => void;
          onPointerUp: () => void;
          onPointerCancel: () => void;
        };
        dragged: boolean;
        drop: "before" | "after" | null;
        up: number | null;
        down: number | null;
        onMove: (index: number) => void;
      }
    | undefined;
}) {
  const [renaming, setRenaming] = useState(false);
  const [confirm, setConfirm] = useState<"delete" | PropertyRecord | null>(null);
  const pages = expanded
    ? [...tree.pages.values()].filter((p) => Object.hasOwn(p.props, property.id))
    : [];
  return (
    <li
      data-property={property.name}
      data-property-id={property.id}
      className={cn(
        "border-b border-border py-1.5",
        reorder?.dragged && "opacity-50",
        reorder?.drop === "before" && "shadow-[inset_0_2px_0_var(--tr-accent)]",
        reorder?.drop === "after" && "shadow-[inset_0_-2px_0_var(--tr-accent)]",
      )}
    >
      <div className="flex min-h-8 items-center gap-2">
        {reorder && (
          <button
            type="button"
            aria-label={t("Drag to move {{name}}", { name: property.name })}
            title={t("Drag to move {{name}}", { name: property.name })}
            className="-ml-6 grid size-5 shrink-0 cursor-grab touch-none place-items-center rounded text-fg-faint hover:bg-bg-hover hover:text-fg active:cursor-grabbing"
            {...reorder.handle}
          >
            <GripVertical className="size-3.5" />
          </button>
        )}
        <TypeIcon type={property.type} className="text-fg-faint" />
        {renaming && doc ? (
          <input
            // biome-ignore lint/a11y/noAutofocus: opened to rename.
            autoFocus
            aria-label={t("Property name")}
            defaultValue={property.name}
            maxLength={MAX_PROPERTY_NAME}
            className="h-7 min-w-0 flex-1 rounded-md border border-accent bg-bg px-1.5 outline-none"
            onBlur={(event) => {
              if (renameProperty(doc, property.id, event.target.value) === "taken") {
                notify(t("This name is already taken."), "error");
              }
              setRenaming(false);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter") event.currentTarget.blur();
              if (event.key === "Escape") setRenaming(false);
            }}
          />
        ) : (
          <span className="min-w-0 flex-1 truncate font-medium">{property.name}</span>
        )}
        <span className="w-32 shrink-0 text-[12px] text-fg-muted">{typeLabel(property.type)}</span>
        <button
          type="button"
          aria-expanded={expanded}
          disabled={count === 0}
          onClick={onToggle}
          className="flex w-28 shrink-0 items-center justify-end gap-1 rounded-md px-1.5 py-0.5 text-[12px] text-fg-muted tabular-nums hover:bg-bg-hover disabled:hover:bg-transparent"
        >
          {uses(count)}
          {count > 0 && (
            <ChevronRight
              className={cn("size-3.5 transition-transform", expanded && "rotate-90")}
            />
          )}
        </button>
        {editable && (
          <Menu>
            <MenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                aria-label={t("Actions on {{name}}", { name: property.name })}
              >
                <MoreHorizontal className="size-4" />
              </Button>
            </MenuTrigger>
            <MenuContent align="end">
              <MenuItem icon={Pencil} onSelect={() => setRenaming(true)}>
                {t("Rename")}
              </MenuItem>
              {doc && <RetypeSub doc={doc} property={property} />}
              {reorder && (
                <>
                  <MenuSeparator />
                  <MenuItem
                    icon={ArrowUp}
                    disabled={reorder.up === null}
                    onSelect={() => reorder.up !== null && reorder.onMove(reorder.up)}
                  >
                    {t("Move up")}
                  </MenuItem>
                  <MenuItem
                    icon={ArrowDown}
                    disabled={reorder.down === null}
                    onSelect={() => reorder.down !== null && reorder.onMove(reorder.down)}
                  >
                    {t("Move down")}
                  </MenuItem>
                </>
              )}
              {others.length > 0 && <MenuSeparator />}
              {others.map((other) => (
                <MenuItem key={other.id} icon={Combine} onSelect={() => setConfirm(other)}>
                  {t("Merge into “{{name}}”", { name: other.name })}
                </MenuItem>
              ))}
              <MenuSeparator />
              <MenuItem
                icon={Trash2}
                danger
                onSelect={() => {
                  if (count === 0 && doc) deleteProperty(doc, property.id);
                  else setConfirm("delete");
                }}
              >
                {t("Delete")}
              </MenuItem>
            </MenuContent>
          </Menu>
        )}
      </div>
      {confirm && doc && (
        <div
          role="alert"
          className="mt-1 flex flex-wrap items-center gap-2 rounded-md bg-bg-subtle px-2 py-1.5 text-[13px]"
        >
          <span className="flex-1">
            {confirm === "delete"
              ? t("Delete “{{name}}” and its values on {{uses}}?", {
                  name: property.name,
                  uses: uses(count).toLowerCase(),
                })
              : t(
                  "Merge “{{name}}” into “{{target}}”? Its values move to “{{target}}”; a page that already has a value keeps it.",
                  { name: property.name, target: confirm.name },
                )}
          </span>
          <Button
            size="sm"
            className={confirm === "delete" ? "border-danger text-danger" : undefined}
            onClick={() => {
              if (confirm === "delete") {
                deleteProperty(doc, property.id);
              } else {
                const result = mergeProperty(doc, property.id, confirm.id);
                notify(
                  result.conflicts > 0
                    ? `${t("Merge done: {{count}} pages moved", { count: result.moved })}, ${t(
                        "{{count}} values already filled kept.",
                        { count: result.conflicts },
                      )}`
                    : `${t("Merge done: {{count}} pages moved", { count: result.moved })}.`,
                );
              }
              setConfirm(null);
            }}
          >
            {confirm === "delete" ? t("Yes, delete") : t("Yes, merge")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirm(null)}>
            {t("Cancel")}
          </Button>
        </div>
      )}
      {expanded && (
        <ul
          // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
          role="list"
          aria-label={t("Pages with {{name}}", { name: property.name })}
          className="mt-1 pl-6"
        >
          {pages.map((page) => (
            <li key={page.id}>
              <button
                type="button"
                onClick={() => navigateToPage(page.id)}
                className="flex h-7 w-full items-center gap-2 rounded-md px-1.5 text-left hover:bg-bg-hover"
              >
                <ItemIcon item={page} className="shrink-0 text-fg-faint" />
                <span className="truncate">{pageLabel(page.title)}</span>
                {tree.isInTrash(page.id) && (
                  <span className="ml-auto text-[12px] text-fg-faint">{t("trash")}</span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}
