import {
  cn,
  Menu,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuTrigger,
  Popover,
  PopoverAnchor,
  PopoverContent,
} from "@trameo/ui";
import {
  createDatabase,
  createFolder,
  createPage,
  type MoveTarget,
  type PageRecord,
  readTree,
  replaceText,
  selectionRoots,
  setIcon,
  type TagSnapshot,
  type TreeSnapshot,
  titleText,
} from "@trameo/workspace";
import {
  ChevronRight,
  Copy,
  CopyPlus,
  FilePlus,
  FolderPlus,
  Link,
  MoreHorizontal,
  PanelTop,
  Pencil,
  Plus,
  SmilePlus,
  Sparkles,
  Table2,
  Tag,
  Trash2,
  X,
} from "lucide-react";
import {
  type DragEvent,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type * as Y from "yjs";
import { useAiMeta } from "./ai-settings.tsx";
import { RowBoundary } from "./boundaries.tsx";
import { copyPageLink } from "./copy-link.ts";
import { deleteItems } from "./delete-items.ts";
import { duplicateAndOpen } from "./duplicate.ts";
import { IconPicker } from "./IconPicker.tsx";
import { ItemIcon } from "./ItemList.tsx";
import { t } from "./i18n.ts";
import { MoveToDialog, movePagesWithValues } from "./moves.tsx";
import { navigateToPage } from "./navigation.ts";
import { openPageInNewTab } from "./tabs.tsx";
import { TagPicker } from "./tags.tsx";
import { createFromTemplateAndOpen } from "./templates.tsx";
import {
  expandAll,
  requestTitleFocus,
  requestWriter,
  setExpanded,
  useExpanded,
} from "./ui-state.ts";
import { pageLabel, useWorkspace } from "./workspace.tsx";

const DRAG_TYPE = "application/x-trameo-page";
const INDENT = 12;

type DropPosition = "before" | "inside" | "after";
interface DropTarget {
  id: string | null; // null = end of the root
  position: DropPosition;
}

interface VisibleRow {
  page: PageRecord;
  depth: number;
  hasChildren: boolean;
}

/**
 * The children shown under an item in the sidebar: none for a database (its rows are in its
 * table), not the days of the personal journal (its calendar shows them, #174).
 */
function shownChildren(
  tree: TreeSnapshot,
  page: PageRecord,
  personal: boolean,
): readonly PageRecord[] {
  if (page.kind === "database") return [];
  const children = tree.children(page.id);
  return personal && page.journalHome ? children.filter((child) => !child.journal) : children;
}

/** The visible rows, in display order (for keyboard navigation). */
function visibleRows(
  tree: TreeSnapshot,
  expanded: ReadonlySet<string>,
  personal: boolean,
): VisibleRow[] {
  const rows: VisibleRow[] = [];
  const todo = tree.children(null).map((page) => ({ page, depth: 0 }));
  todo.reverse();
  for (let next = todo.pop(); next !== undefined; next = todo.pop()) {
    const { page, depth } = next;
    const children = shownChildren(tree, page, personal);
    rows.push({ page, depth, hasChildren: children.length > 0 });
    if (!expanded.has(page.id)) continue;
    for (const child of [...children].reverse()) todo.push({ page: child, depth: depth + 1 });
  }
  return rows;
}

export function createAndOpen(doc: Y.Doc, parent: string | null): void {
  // A folder with a default template starts its new pages from it (ADR 0017).
  const tree = readTree(doc);
  const template = parent === null ? null : (tree.get(parent)?.defaultTemplate ?? null);
  if (template !== null && tree.templates.some((t) => t.id === template)) {
    void createFromTemplateAndOpen(doc, template, parent);
    return;
  }
  const id = createPage(doc, { parent });
  if (parent !== null) setExpanded(parent, true);
  requestTitleFocus(id);
  navigateToPage(id);
}

/** A new subpage, opened with the prompt of the assistant (#78). */
function createAndWrite(doc: Y.Doc, parent: string): void {
  const id = createPage(doc, { parent });
  setExpanded(parent, true);
  requestWriter(id);
  navigateToPage(id);
}

export function createDatabaseAndOpen(doc: Y.Doc, parent: string | null): void {
  const id = createDatabase(doc, { parent });
  if (parent !== null) setExpanded(parent, true);
  requestTitleFocus(id);
  navigateToPage(id);
}

export function createFolderAndOpen(doc: Y.Doc, parent: string | null): void {
  const id = createFolder(doc, { parent });
  if (parent !== null) setExpanded(parent, true);
  requestTitleFocus(id);
  navigateToPage(id);
}

export function PageTree({
  doc,
  tree,
  tags,
  currentPageId,
  readOnly = false,
}: {
  doc: Y.Doc;
  tree: TreeSnapshot;
  tags: TagSnapshot;
  currentPageId: string | null;
  /** Reader: navigates, without creating, renaming, moving or deleting. */
  readOnly?: boolean;
}) {
  const expanded = useExpanded();
  const meta = useAiMeta();
  const aiOn = !readOnly && meta.data?.available === true && meta.data.enabled;
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  // Pages being dragged: the selection when the dragged row is in it, else that row.
  const [dragIds, setDragIds] = useState<readonly string[] | null>(null);
  const [drop, setDrop] = useState<DropTarget | null>(null);
  const treeRef = useRef<HTMLDivElement>(null);
  // Several items selected with Ctrl/⌘ or Shift (#17): moved or trashed together.
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const anchor = useRef<string | null>(null);
  const [movingSelection, setMovingSelection] = useState(false);
  const selected = useMemo(
    () => new Set([...picked].filter((id) => tree.get(id) && !tree.isInTrash(id))),
    [picked, tree],
  );

  // The open page is always visible: its parents are unfolded.
  useEffect(() => {
    if (currentPageId) expandAll(tree.ancestors(currentPageId).map((p) => p.id));
  }, [currentPageId, tree]);

  const personal = useWorkspace().info?.personal === true;
  const rows = useMemo(() => visibleRows(tree, expanded, personal), [tree, expanded, personal]);
  const tabStop =
    rows.find((r) => r.page.id === focusedId)?.page.id ??
    rows.find((r) => r.page.id === currentPageId)?.page.id ??
    rows[0]?.page.id;

  const focusRow = useCallback((id: string) => {
    setFocusedId(id);
    treeRef.current?.querySelector<HTMLElement>(`[data-page-id="${id}"]`)?.focus();
  }, []);

  const clearSelection = () => {
    setPicked(new Set());
    anchor.current = null;
  };

  /** A click on a row: Ctrl/⌘ adds or removes it, Shift selects a range, else it opens. */
  const onRowClick = (page: PageRecord, event: MouseEvent) => {
    if (!readOnly && (event.metaKey || event.ctrlKey)) {
      const next = new Set(selected);
      // The open page joins the selection when it starts.
      if (next.size === 0 && currentPageId && currentPageId !== page.id) next.add(currentPageId);
      if (next.has(page.id)) next.delete(page.id);
      else next.add(page.id);
      setPicked(next);
      anchor.current = page.id;
      return;
    }
    if (!readOnly && event.shiftKey) {
      const from = anchor.current ?? currentPageId ?? page.id;
      const a = rows.findIndex((r) => r.page.id === from);
      const b = rows.findIndex((r) => r.page.id === page.id);
      if (a >= 0 && b >= 0) {
        const [lo, hi] = a < b ? [a, b] : [b, a];
        setPicked(new Set(rows.slice(lo, hi + 1).map((r) => r.page.id)));
        window.getSelection()?.removeAllRanges();
        return;
      }
    }
    clearSelection();
    anchor.current = page.id;
    navigateToPage(page.id);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (renamingId) return;
    if (event.key === "Escape" && selected.size > 0) {
      clearSelection();
      event.preventDefault();
      return;
    }
    const id = (event.target as HTMLElement).closest<HTMLElement>("[data-page-id]")?.dataset.pageId;
    const index = rows.findIndex((r) => r.page.id === id);
    const row = rows[index];
    if (!row) return;
    const go = (next: VisibleRow | undefined) => next && focusRow(next.page.id);
    switch (event.key) {
      case "ArrowDown":
        go(rows[index + 1]);
        break;
      case "ArrowUp":
        go(rows[index - 1]);
        break;
      case "Home":
        go(rows[0]);
        break;
      case "End":
        go(rows[rows.length - 1]);
        break;
      case "ArrowRight":
        if (row.hasChildren && !expanded.has(row.page.id)) setExpanded(row.page.id, true);
        else if (row.hasChildren) go(rows[index + 1]);
        break;
      case "ArrowLeft":
        if (row.hasChildren && expanded.has(row.page.id)) setExpanded(row.page.id, false);
        else if (row.page.parent) focusRow(row.page.parent);
        break;
      case "Enter":
      case " ":
        navigateToPage(row.page.id);
        break;
      case "F2":
        if (!readOnly) setRenamingId(row.page.id);
        break;
      default:
        return;
    }
    event.preventDefault();
  };

  // --- Drag and drop ------------------------------------------------------

  const canDropOn = (target: string) =>
    dragIds !== null && !dragIds.some((id) => tree.isWithin(target, id));

  const onDragOver = (event: DragEvent, page: PageRecord) => {
    if (!event.dataTransfer.types.includes(DRAG_TYPE) || !canDropOn(page.id)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    const box = event.currentTarget.getBoundingClientRect();
    const y = (event.clientY - box.top) / box.height;
    const position: DropPosition = y < 0.25 ? "before" : y > 0.75 ? "after" : "inside";
    if (drop?.id !== page.id || drop.position !== position) setDrop({ id: page.id, position });
  };

  const applyDrop = (target: DropTarget) => {
    if (!dragIds) return;
    const moving = new Set(dragIds);
    const others = (parent: string | null) =>
      tree.children(parent).filter((p) => !moving.has(p.id));
    // Values move with the pages when they enter or leave a database (#4).
    const move = (to: MoveTarget) =>
      movePagesWithValues(doc, dragIds, to).then((n) => {
        if (n > 0 && dragIds.length > 1) clearSelection();
        return n > 0;
      });
    if (target.id === null) {
      void move({ parent: null, index: others(null).length });
      return;
    }
    const page = tree.get(target.id);
    if (!page || moving.has(page.id)) return;
    if (target.position === "inside") {
      void move({ parent: page.id, index: others(page.id).length }).then((moved) => {
        if (moved && page.kind !== "database") setExpanded(page.id, true);
      });
      return;
    }
    const siblings = others(page.parent);
    const at = siblings.findIndex((p) => p.id === page.id);
    void move({
      parent: page.parent,
      index: at + (target.position === "after" ? 1 : 0),
    });
  };

  const endDrag = () => {
    setDragIds(null);
    setDrop(null);
  };

  const renderLevel = (pages: readonly PageRecord[], depth: number) =>
    pages.map((page) => {
      const children = shownChildren(tree, page, personal);
      const open = children.length > 0 && expanded.has(page.id);
      return (
        <div
          key={page.id}
          role="treeitem"
          aria-level={depth + 1}
          aria-expanded={children.length > 0 ? open : undefined}
          aria-selected={selected.size > 1 ? selected.has(page.id) : page.id === currentPageId}
          aria-label={pageLabel(page.title)}
          data-page-id={page.id}
          tabIndex={page.id === tabStop ? 0 : -1}
          onFocus={(event) => {
            if (event.target === event.currentTarget) setFocusedId(page.id);
          }}
          className="outline-none [&:focus-visible>div]:outline-2 [&:focus-visible>div]:outline-accent"
        >
          <RowBoundary resetKey={page}>
            <TreeRow
              page={page}
              depth={depth}
              hasChildren={children.length > 0}
              open={open}
              active={page.id === currentPageId}
              renaming={renamingId === page.id}
              dragging={dragIds?.includes(page.id) ?? false}
              selected={selected.has(page.id)}
              drop={drop?.id === page.id ? drop.position : null}
              readOnly={readOnly}
              onToggle={() => setExpanded(page.id, !open)}
              onClick={(event) => onRowClick(page, event)}
              onAddChild={() => createAndOpen(doc, page.id)}
              onAddWritten={
                aiOn && page.kind !== "database" ? () => createAndWrite(doc, page.id) : null
              }
              onAddFolder={() => createFolderAndOpen(doc, page.id)}
              onAddDatabase={() => createDatabaseAndOpen(doc, page.id)}
              tagPicker={
                page.kind === "page" ? (
                  <TagPicker doc={doc} pageId={page.id} pageTags={page.tags} tags={tags} />
                ) : null
              }
              onIcon={(icon) => setIcon(doc, page.id, icon)}
              onRename={() => setRenamingId(page.id)}
              onRenamed={(title) => {
                const text = titleText(doc, page.id);
                if (text && title !== null) replaceText(text, title);
                setRenamingId(null);
                focusRow(page.id);
              }}
              onTrash={() => deleteItems(doc, [page.id])}
              onDuplicate={
                page.kind === "page" || page.kind === "database"
                  ? (withChildren) => void duplicateAndOpen(doc, page.id, withChildren)
                  : null
              }
              withChildrenLabel={
                tree.children(page.id).length === 0
                  ? null
                  : page.kind === "database"
                    ? t("Duplicate with rows")
                    : t("Duplicate with subpages")
              }
              onDragStart={(event) => {
                const ids =
                  selected.has(page.id) && selected.size > 1
                    ? selectionRoots(tree, selected)
                    : [page.id];
                if (!selected.has(page.id)) clearSelection();
                event.dataTransfer.setData(DRAG_TYPE, ids.join(","));
                event.dataTransfer.setData(
                  "text/plain",
                  ids.length > 1
                    ? t("{{count}} items", { count: ids.length })
                    : pageLabel(page.title),
                );
                event.dataTransfer.effectAllowed = "move";
                setDragIds(ids);
              }}
              onDragOver={(event) => onDragOver(event, page)}
              onDrop={(event) => {
                event.preventDefault();
                if (drop) applyDrop(drop);
                endDrag();
              }}
              onDragEnd={endDrag}
            />
          </RowBoundary>
          {open && (
            // biome-ignore lint/a11y/useSemanticElements: group of an ARIA tree, not a set of fields
            <div role="group" className="flex flex-col gap-px">
              {renderLevel(children, depth + 1)}
            </div>
          )}
        </div>
      );
    });

  const selection = selectionRoots(tree, selected);
  return (
    <>
      {selected.size > 1 && !readOnly && (
        <div
          role="toolbar"
          aria-label={t("Selection")}
          className="mb-1 flex items-center gap-1 rounded-md bg-accent-subtle px-2 py-1 text-[12px] text-fg"
        >
          <span className="mr-auto">{t("{{count}} selected", { count: selected.size })}</span>
          <button
            type="button"
            className="rounded px-1.5 py-0.5 hover:bg-bg-hover"
            onClick={() => setMovingSelection(true)}
          >
            {t("Move…")}
          </button>
          <button
            type="button"
            className="rounded px-1.5 py-0.5 text-danger hover:bg-bg-hover"
            onClick={() => {
              deleteItems(doc, selection);
              clearSelection();
            }}
          >
            {t("Trash")}
          </button>
          <button
            type="button"
            aria-label={t("Cancel the selection")}
            className="grid size-5 place-items-center rounded hover:bg-bg-hover"
            onClick={clearSelection}
          >
            <X className="size-3.5" />
          </button>
        </div>
      )}
      <MoveToDialog
        root={doc}
        pageIds={selection}
        open={movingSelection}
        onOpenChange={setMovingSelection}
        onMoved={(n) => n > 0 && clearSelection()}
      />
      <div
        ref={treeRef}
        role="tree"
        aria-multiselectable={!readOnly || undefined}
        aria-label={t("Pages")}
        className="flex flex-col gap-px"
        onKeyDown={onKeyDown}
      >
        {renderLevel(tree.children(null), 0)}
      </div>
      {/* Drop zone under the tree: brings a page back to the root, last. */}
      <div
        aria-hidden
        className={cn("h-4 rounded-md", drop?.id === null && dragIds && "border-t-2 border-accent")}
        onDragOver={(event) => {
          if (!event.dataTransfer.types.includes(DRAG_TYPE)) return;
          event.preventDefault();
          if (drop?.id !== null) setDrop({ id: null, position: "after" });
        }}
        onDrop={(event) => {
          event.preventDefault();
          applyDrop({ id: null, position: "after" });
          endDrag();
        }}
      />
    </>
  );
}

function TreeRow({
  page,
  depth,
  hasChildren,
  open,
  active,
  renaming,
  dragging,
  selected,
  drop,
  readOnly,
  onToggle,
  onClick,
  onAddChild,
  onAddWritten,
  onAddFolder,
  onAddDatabase,
  tagPicker,
  onIcon,
  onRename,
  onRenamed,
  onTrash,
  onDuplicate,
  withChildrenLabel,
  onDragStart,
  onDragOver,
  onDrop,
  onDragEnd,
}: {
  page: PageRecord;
  depth: number;
  hasChildren: boolean;
  open: boolean;
  active: boolean;
  renaming: boolean;
  dragging: boolean;
  /** Part of a selection of several items. */
  selected: boolean;
  drop: DropPosition | null;
  readOnly: boolean;
  onToggle: () => void;
  onClick: (event: MouseEvent) => void;
  onAddChild: () => void;
  /** A subpage written by the assistant, when AI is on. */
  onAddWritten: (() => void) | null;
  onAddFolder: () => void;
  onAddDatabase: () => void;
  /** Tag picker (pages only), opened from the menu. */
  tagPicker: ReactNode;
  onIcon: (icon: string | null) => void;
  onRename: () => void;
  onRenamed: (title: string | null) => void;
  onTrash: () => void;
  /** Pages and databases: duplicates the item, with its subpages or rows when asked. */
  onDuplicate: ((withChildren: boolean) => void) | null;
  /** The entry duplicating the subpages or rows, when there are some. */
  withChildrenLabel: string | null;
  onDragStart: (event: DragEvent) => void;
  onDragOver: (event: DragEvent) => void;
  onDrop: (event: DragEvent) => void;
  onDragEnd: () => void;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  // Tags or icon picker, opened from the menu once it has closed (so that the menu
  // does not take the focus back).
  const [panel, setPanel] = useState<"tags" | "icon" | null>(null);
  const nextPanel = useRef<"tags" | "icon" | null>(null);
  // An item created from the menu takes the focus in its title (#434): it is created once
  // the menu has closed, so that the menu neither keeps the focus nor gives it back to
  // its trigger.
  const pendingCreation = useRef<(() => void) | null>(null);
  const creating = (create: () => void) => () => {
    pendingCreation.current = create;
  };
  const folder = page.kind === "folder";
  const database = page.kind === "database";
  const label = pageLabel(page.title);
  return (
    <Popover open={panel !== null} onOpenChange={(open) => !open && setPanel(null)}>
      <PopoverAnchor asChild>
        {/* biome-ignore lint/a11y/noStaticElementInteractions: the row relays to the parent treeitem, focusable and keyboard-driven */}
        {/* biome-ignore lint/a11y/useKeyWithClickEvents: the keyboard is handled at the tree level (tree role) */}
        <div
          draggable={!renaming && !readOnly}
          onDragStart={onDragStart}
          onDragOver={onDragOver}
          onDrop={onDrop}
          onDragEnd={onDragEnd}
          onClick={renaming ? undefined : onClick}
          // The middle button opens the item in a new tab (#186).
          onMouseDown={(event) => {
            if (event.button === 1) event.preventDefault();
          }}
          onAuxClick={(event) => {
            if (event.button !== 1 || renaming) return;
            event.preventDefault();
            openPageInNewTab(page.id);
          }}
          onDoubleClick={renaming || readOnly ? undefined : onRename}
          style={{ paddingLeft: 4 + depth * INDENT }}
          className={cn(
            "group relative flex h-7 cursor-pointer items-center gap-1 rounded-md pr-1 text-[13px] transition-colors duration-150",
            selected
              ? "bg-accent-subtle text-fg"
              : active
                ? "bg-bg-active font-medium text-fg"
                : "text-fg-muted hover:bg-bg-hover hover:text-fg",
            dragging && "opacity-40",
            drop === "inside" && "bg-accent-subtle ring-1 ring-accent",
          )}
        >
          {drop === "before" && <DropLine className="top-0" indent={4 + depth * INDENT} />}
          {drop === "after" && <DropLine className="bottom-0" indent={4 + depth * INDENT} />}
          <button
            type="button"
            tabIndex={-1}
            aria-hidden
            onClick={(event) => {
              event.stopPropagation();
              if (hasChildren) onToggle();
            }}
            className={cn(
              "grid size-5 shrink-0 place-items-center rounded text-fg-faint",
              hasChildren ? "hover:bg-bg-active hover:text-fg" : "invisible",
            )}
          >
            <ChevronRight
              className={cn("size-3.5 transition-transform duration-150", open && "rotate-90")}
            />
          </button>
          <ItemIcon item={page} open={folder && open} />
          {renaming ? (
            <RenameInput initial={page.title} onDone={onRenamed} />
          ) : (
            <span className={cn("min-w-0 flex-1 truncate", !page.title.trim() && "text-fg-faint")}>
              {pageLabel(page.title)}
            </span>
          )}
          {!renaming && (
            <span
              className={cn(
                "ml-auto flex shrink-0 items-center opacity-0 transition-opacity group-hover:opacity-100",
                menuOpen && "opacity-100",
              )}
            >
              <Menu open={menuOpen} onOpenChange={setMenuOpen}>
                <MenuTrigger asChild>
                  <button
                    type="button"
                    tabIndex={-1}
                    aria-label={t("Actions on {{name}}", { name: label })}
                    onClick={(event) => event.stopPropagation()}
                    className="grid size-5 place-items-center rounded text-fg-faint hover:bg-bg-active hover:text-fg"
                  >
                    <MoreHorizontal className="size-3.5" />
                  </button>
                </MenuTrigger>
                <MenuContent
                  onClick={(event) => event.stopPropagation()}
                  onCloseAutoFocus={(event) => {
                    const create = pendingCreation.current;
                    if (create) {
                      pendingCreation.current = null;
                      event.preventDefault();
                      create();
                      return;
                    }
                    if (!nextPanel.current) return;
                    setPanel(nextPanel.current);
                    nextPanel.current = null;
                    event.preventDefault();
                  }}
                >
                  {!readOnly && (
                    <>
                      <MenuItem icon={FilePlus} onSelect={creating(onAddChild)}>
                        {database
                          ? t("New row")
                          : folder
                            ? t("New page in this folder")
                            : t("Add a subpage")}
                      </MenuItem>
                      {onAddWritten && (
                        <MenuItem icon={Sparkles} onSelect={onAddWritten}>
                          {t("Write a subpage with the assistant…")}
                        </MenuItem>
                      )}
                      {!database && (
                        <>
                          <MenuItem icon={FolderPlus} onSelect={creating(onAddFolder)}>
                            {folder ? t("New subfolder") : t("Add a subfolder")}
                          </MenuItem>
                          <MenuItem icon={Table2} onSelect={creating(onAddDatabase)}>
                            {t("Add a database")}
                          </MenuItem>
                        </>
                      )}
                      <MenuItem icon={Pencil} onSelect={onRename}>
                        {t("Rename")}
                      </MenuItem>
                      <MenuItem
                        icon={SmilePlus}
                        onSelect={() => {
                          nextPanel.current = "icon";
                        }}
                      >
                        {page.icon ? t("Change the icon…") : t("Add an icon…")}
                      </MenuItem>
                      {tagPicker && (
                        <MenuItem
                          icon={Tag}
                          onSelect={() => {
                            nextPanel.current = "tags";
                          }}
                        >
                          {t("Tags…")}
                        </MenuItem>
                      )}
                      <MenuSeparator />
                    </>
                  )}
                  <MenuItem icon={Link} onSelect={() => void copyPageLink(page.id)}>
                    {t("Copy link")}
                  </MenuItem>
                  <MenuItem icon={PanelTop} onSelect={() => openPageInNewTab(page.id)}>
                    {t("Open in a new tab")}
                  </MenuItem>
                  {!readOnly && (
                    <>
                      <MenuSeparator />
                      {onDuplicate && (
                        <>
                          <MenuItem icon={Copy} onSelect={() => onDuplicate(false)}>
                            {database && withChildrenLabel
                              ? t("Duplicate without rows")
                              : t("Duplicate")}
                          </MenuItem>
                          {withChildrenLabel && (
                            <MenuItem icon={CopyPlus} onSelect={() => onDuplicate(true)}>
                              {withChildrenLabel}
                            </MenuItem>
                          )}
                        </>
                      )}
                      <MenuItem icon={Trash2} danger onSelect={onTrash}>
                        {t("Move to the trash")}
                      </MenuItem>
                    </>
                  )}
                </MenuContent>
              </Menu>
              {!readOnly && (
                <button
                  type="button"
                  tabIndex={-1}
                  aria-label={
                    database
                      ? t("New row in {{name}}", { name: label })
                      : folder
                        ? t("New page in {{name}}", { name: label })
                        : t("Add a subpage to {{name}}", { name: label })
                  }
                  title={
                    database
                      ? t("New row")
                      : folder
                        ? t("New page in this folder")
                        : t("Add a subpage")
                  }
                  onClick={(event) => {
                    event.stopPropagation();
                    onAddChild();
                  }}
                  className="grid size-5 place-items-center rounded text-fg-faint hover:bg-bg-active hover:text-fg"
                >
                  <Plus className="size-3.5" />
                </button>
              )}
            </span>
          )}
        </div>
      </PopoverAnchor>
      {panel === "tags" && tagPicker && (
        <PopoverContent
          side="right"
          onClick={(event) => event.stopPropagation()}
          onKeyDown={(event) => event.stopPropagation()}
          aria-label={t("Tags of {{name}}", { name: label })}
        >
          {tagPicker}
        </PopoverContent>
      )}
      {panel === "icon" && (
        <PopoverContent
          side="right"
          className="w-auto p-2"
          onClick={(event) => event.stopPropagation()}
          onKeyDown={(event) => event.stopPropagation()}
          aria-label={t("Icon of {{name}}", { name: label })}
        >
          <IconPicker
            value={page.icon}
            onChange={(icon) => {
              onIcon(icon);
              setPanel(null);
            }}
          />
        </PopoverContent>
      )}
    </Popover>
  );
}

function DropLine({ className, indent }: { className: string; indent: number }) {
  return (
    <span
      aria-hidden
      style={{ left: indent }}
      className={cn("pointer-events-none absolute right-1 h-0.5 rounded bg-accent", className)}
    />
  );
}

function RenameInput({
  initial,
  onDone,
}: {
  initial: string;
  onDone: (title: string | null) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const done = useRef(false);
  useEffect(() => {
    ref.current?.focus();
    ref.current?.select();
  }, []);
  const finish = (title: string | null) => {
    if (done.current) return;
    done.current = true;
    onDone(title);
  };
  return (
    <input
      ref={ref}
      defaultValue={initial}
      aria-label={t("New title")}
      placeholder={t("Untitled")}
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => {
        event.stopPropagation();
        if (event.key === "Enter") finish(event.currentTarget.value);
        if (event.key === "Escape") finish(null);
      }}
      onBlur={(event) => finish(event.currentTarget.value)}
      className="h-6 min-w-0 flex-1 rounded border border-accent bg-bg px-1.5 text-[13px] text-fg outline-none"
    />
  );
}
