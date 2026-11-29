import { cn, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@trameo/ui";
import {
  createPage,
  movePage,
  type PageRecord,
  replaceText,
  type TreeSnapshot,
  titleText,
  trashPage,
} from "@trameo/workspace";
import {
  ChevronRight,
  FilePlus,
  FileText,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import {
  type DragEvent,
  type KeyboardEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type * as Y from "yjs";
import { navigateToPage } from "./navigation.ts";
import { expandAll, requestTitleFocus, setExpanded, useExpanded } from "./ui-state.ts";
import { pageLabel } from "./workspace.tsx";

const DRAG_TYPE = "application/x-trameo-page";
const INDENT = 12;

type DropPosition = "before" | "inside" | "after";
interface DropTarget {
  id: string | null; // null = fin de la racine
  position: DropPosition;
}

interface VisibleRow {
  page: PageRecord;
  depth: number;
  hasChildren: boolean;
}

/** Les lignes visibles, dans l'ordre d'affichage (pour la navigation au clavier). */
function visibleRows(tree: TreeSnapshot, expanded: ReadonlySet<string>): VisibleRow[] {
  const rows: VisibleRow[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const page of tree.children(parent)) {
      const hasChildren = tree.children(page.id).length > 0;
      rows.push({ page, depth, hasChildren });
      if (hasChildren && expanded.has(page.id)) walk(page.id, depth + 1);
    }
  };
  walk(null, 0);
  return rows;
}

export function createAndOpen(doc: Y.Doc, parent: string | null): void {
  const id = createPage(doc, { parent });
  if (parent !== null) setExpanded(parent, true);
  requestTitleFocus(id);
  navigateToPage(id);
}

export function PageTree({
  doc,
  tree,
  currentPageId,
  readOnly = false,
}: {
  doc: Y.Doc;
  tree: TreeSnapshot;
  currentPageId: string | null;
  /** Lecteur : on navigue, sans créer, renommer, déplacer ni supprimer. */
  readOnly?: boolean;
}) {
  const expanded = useExpanded();
  const [focusedId, setFocusedId] = useState<string | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [drop, setDrop] = useState<DropTarget | null>(null);
  const treeRef = useRef<HTMLDivElement>(null);

  // La page ouverte est toujours visible : on déplie ses parentes.
  useEffect(() => {
    if (currentPageId) expandAll(tree.ancestors(currentPageId).map((p) => p.id));
  }, [currentPageId, tree]);

  const rows = useMemo(() => visibleRows(tree, expanded), [tree, expanded]);
  const tabStop =
    rows.find((r) => r.page.id === focusedId)?.page.id ??
    rows.find((r) => r.page.id === currentPageId)?.page.id ??
    rows[0]?.page.id;

  const focusRow = useCallback((id: string) => {
    setFocusedId(id);
    treeRef.current?.querySelector<HTMLElement>(`[data-page-id="${id}"]`)?.focus();
  }, []);

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (renamingId) return;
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

  // --- Glisser-déposer ------------------------------------------------------

  const canDropOn = (target: string) => dragId !== null && !tree.isWithin(target, dragId);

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
    if (!dragId) return;
    if (target.id === null) {
      const roots = tree.children(null).filter((p) => p.id !== dragId);
      movePage(doc, dragId, { parent: null, index: roots.length });
      return;
    }
    const page = tree.get(target.id);
    if (!page) return;
    if (target.position === "inside") {
      const children = tree.children(page.id).filter((p) => p.id !== dragId);
      if (movePage(doc, dragId, { parent: page.id, index: children.length })) {
        setExpanded(page.id, true);
      }
      return;
    }
    const siblings = tree.children(page.parent).filter((p) => p.id !== dragId);
    const at = siblings.findIndex((p) => p.id === page.id);
    movePage(doc, dragId, {
      parent: page.parent,
      index: at + (target.position === "after" ? 1 : 0),
    });
  };

  const endDrag = () => {
    setDragId(null);
    setDrop(null);
  };

  const renderLevel = (parent: string | null, depth: number) =>
    tree.children(parent).map((page) => {
      const children = tree.children(page.id);
      const open = children.length > 0 && expanded.has(page.id);
      return (
        <div
          key={page.id}
          role="treeitem"
          aria-level={depth + 1}
          aria-expanded={children.length > 0 ? open : undefined}
          aria-selected={page.id === currentPageId}
          aria-label={pageLabel(page.title)}
          data-page-id={page.id}
          tabIndex={page.id === tabStop ? 0 : -1}
          onFocus={(event) => {
            if (event.target === event.currentTarget) setFocusedId(page.id);
          }}
          className="outline-none [&:focus-visible>div]:outline-2 [&:focus-visible>div]:outline-accent"
        >
          <TreeRow
            page={page}
            depth={depth}
            hasChildren={children.length > 0}
            open={open}
            active={page.id === currentPageId}
            renaming={renamingId === page.id}
            dragging={dragId === page.id}
            drop={drop?.id === page.id ? drop.position : null}
            readOnly={readOnly}
            onToggle={() => setExpanded(page.id, !open)}
            onOpen={() => navigateToPage(page.id)}
            onAddChild={() => createAndOpen(doc, page.id)}
            onRename={() => setRenamingId(page.id)}
            onRenamed={(title) => {
              const text = titleText(doc, page.id);
              if (text && title !== null) replaceText(text, title);
              setRenamingId(null);
              focusRow(page.id);
            }}
            onTrash={() => trashPage(doc, page.id)}
            onDragStart={(event) => {
              event.dataTransfer.setData(DRAG_TYPE, page.id);
              event.dataTransfer.setData("text/plain", pageLabel(page.title));
              event.dataTransfer.effectAllowed = "move";
              setDragId(page.id);
            }}
            onDragOver={(event) => onDragOver(event, page)}
            onDrop={(event) => {
              event.preventDefault();
              if (drop) applyDrop(drop);
              endDrag();
            }}
            onDragEnd={endDrag}
          />
          {open && (
            // biome-ignore lint/a11y/useSemanticElements: groupe d'un arbre ARIA, pas un ensemble de champs
            <div role="group" className="flex flex-col gap-px">
              {renderLevel(page.id, depth + 1)}
            </div>
          )}
        </div>
      );
    });

  return (
    <>
      <div
        ref={treeRef}
        role="tree"
        aria-label="Pages"
        className="flex flex-col gap-px"
        onKeyDown={onKeyDown}
      >
        {renderLevel(null, 0)}
      </div>
      {/* Zone de dépôt sous l'arbre : ramène une page à la racine, en dernier. */}
      <div
        aria-hidden
        className={cn("h-4 rounded-md", drop?.id === null && dragId && "border-t-2 border-accent")}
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
  drop,
  readOnly,
  onToggle,
  onOpen,
  onAddChild,
  onRename,
  onRenamed,
  onTrash,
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
  drop: DropPosition | null;
  readOnly: boolean;
  onToggle: () => void;
  onOpen: () => void;
  onAddChild: () => void;
  onRename: () => void;
  onRenamed: (title: string | null) => void;
  onTrash: () => void;
  onDragStart: (event: DragEvent) => void;
  onDragOver: (event: DragEvent) => void;
  onDrop: (event: DragEvent) => void;
  onDragEnd: () => void;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: la ligne relaie au treeitem parent, focusable et piloté au clavier
    // biome-ignore lint/a11y/useKeyWithClickEvents: le clavier est géré au niveau de l'arbre (rôle tree)
    <div
      draggable={!renaming && !readOnly}
      onDragStart={onDragStart}
      onDragOver={onDragOver}
      onDrop={onDrop}
      onDragEnd={onDragEnd}
      onClick={renaming ? undefined : onOpen}
      onDoubleClick={renaming || readOnly ? undefined : onRename}
      style={{ paddingLeft: 4 + depth * INDENT }}
      className={cn(
        "group relative flex h-7 cursor-pointer items-center gap-1 rounded-md pr-1 text-[13px] transition-colors duration-150",
        active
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
      {page.icon ? (
        <span className="grid size-4 shrink-0 place-items-center text-[13px] leading-none">
          {page.icon}
        </span>
      ) : (
        <FileText className="size-4 shrink-0" />
      )}
      {renaming ? (
        <RenameInput initial={page.title} onDone={onRenamed} />
      ) : (
        <span className={cn("min-w-0 flex-1 truncate", !page.title.trim() && "text-fg-faint")}>
          {pageLabel(page.title)}
        </span>
      )}
      {!renaming && !readOnly && (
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
                aria-label={`Actions sur ${pageLabel(page.title)}`}
                onClick={(event) => event.stopPropagation()}
                className="grid size-5 place-items-center rounded text-fg-faint hover:bg-bg-active hover:text-fg"
              >
                <MoreHorizontal className="size-3.5" />
              </button>
            </MenuTrigger>
            <MenuContent onClick={(event) => event.stopPropagation()}>
              <MenuItem icon={FilePlus} onSelect={onAddChild}>
                Ajouter une sous-page
              </MenuItem>
              <MenuItem icon={Pencil} onSelect={onRename}>
                Renommer
              </MenuItem>
              <MenuSeparator />
              <MenuItem icon={Trash2} danger onSelect={onTrash}>
                Mettre à la corbeille
              </MenuItem>
            </MenuContent>
          </Menu>
          <button
            type="button"
            tabIndex={-1}
            aria-label={`Ajouter une sous-page à ${pageLabel(page.title)}`}
            title="Ajouter une sous-page"
            onClick={(event) => {
              event.stopPropagation();
              onAddChild();
            }}
            className="grid size-5 place-items-center rounded text-fg-faint hover:bg-bg-active hover:text-fg"
          >
            <Plus className="size-3.5" />
          </button>
        </span>
      )}
    </div>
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
      aria-label="Nouveau titre"
      placeholder="Sans titre"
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
