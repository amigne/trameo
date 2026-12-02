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
  setIcon,
  type TagSnapshot,
  type TreeSnapshot,
  titleText,
  trashPage,
} from "@trameo/workspace";
import {
  ChevronRight,
  FilePlus,
  FolderPlus,
  MoreHorizontal,
  Pencil,
  Plus,
  SmilePlus,
  Table2,
  Tag,
  Trash2,
} from "lucide-react";
import {
  type DragEvent,
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type * as Y from "yjs";
import { IconPicker } from "./IconPicker.tsx";
import { ItemIcon } from "./ItemList.tsx";
import { movePageWithValues } from "./moves.tsx";
import { navigateToPage } from "./navigation.ts";
import { TagPicker } from "./tags.tsx";
import { createFromTemplateAndOpen } from "./templates.tsx";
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
      // The rows of a database are shown in its table, not in the sidebar.
      const hasChildren = page.kind !== "database" && tree.children(page.id).length > 0;
      rows.push({ page, depth, hasChildren });
      if (hasChildren && expanded.has(page.id)) walk(page.id, depth + 1);
    }
  };
  walk(null, 0);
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
    // Values move with the page when it enters or leaves a database (#4).
    const move = (to: MoveTarget) => movePageWithValues(doc, dragId, to);
    if (target.id === null) {
      const roots = tree.children(null).filter((p) => p.id !== dragId);
      void move({ parent: null, index: roots.length });
      return;
    }
    const page = tree.get(target.id);
    if (!page) return;
    if (target.position === "inside") {
      const children = tree.children(page.id).filter((p) => p.id !== dragId);
      void move({ parent: page.id, index: children.length }).then((moved) => {
        if (moved && page.kind !== "database") setExpanded(page.id, true);
      });
      return;
    }
    const siblings = tree.children(page.parent).filter((p) => p.id !== dragId);
    const at = siblings.findIndex((p) => p.id === page.id);
    void move({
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
      // The rows of a database are shown in its table, not in the sidebar.
      const children = page.kind === "database" ? [] : tree.children(page.id);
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
  onAddFolder,
  onAddDatabase,
  tagPicker,
  onIcon,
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
  onAddFolder: () => void;
  onAddDatabase: () => void;
  /** Sélecteur de tags (pages seulement), ouvert depuis le menu. */
  tagPicker: ReactNode;
  onIcon: (icon: string | null) => void;
  onRename: () => void;
  onRenamed: (title: string | null) => void;
  onTrash: () => void;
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
  const folder = page.kind === "folder";
  const database = page.kind === "database";
  const label = pageLabel(page.title);
  return (
    <Popover open={panel !== null} onOpenChange={(open) => !open && setPanel(null)}>
      <PopoverAnchor asChild>
        {/* biome-ignore lint/a11y/noStaticElementInteractions: la ligne relaie au treeitem parent, focusable et piloté au clavier */}
        {/* biome-ignore lint/a11y/useKeyWithClickEvents: le clavier est géré au niveau de l'arbre (rôle tree) */}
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
          <ItemIcon item={page} open={folder && open} />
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
                    aria-label={`Actions sur ${label}`}
                    onClick={(event) => event.stopPropagation()}
                    className="grid size-5 place-items-center rounded text-fg-faint hover:bg-bg-active hover:text-fg"
                  >
                    <MoreHorizontal className="size-3.5" />
                  </button>
                </MenuTrigger>
                <MenuContent
                  onClick={(event) => event.stopPropagation()}
                  onCloseAutoFocus={(event) => {
                    if (!nextPanel.current) return;
                    setPanel(nextPanel.current);
                    nextPanel.current = null;
                    event.preventDefault();
                  }}
                >
                  <MenuItem icon={FilePlus} onSelect={onAddChild}>
                    {database
                      ? "Nouvelle ligne"
                      : folder
                        ? "Nouvelle page dans ce dossier"
                        : "Ajouter une sous-page"}
                  </MenuItem>
                  {!database && (
                    <>
                      <MenuItem icon={FolderPlus} onSelect={onAddFolder}>
                        {folder ? "Nouveau sous-dossier" : "Ajouter un sous-dossier"}
                      </MenuItem>
                      <MenuItem icon={Table2} onSelect={onAddDatabase}>
                        Ajouter une base de données
                      </MenuItem>
                    </>
                  )}
                  <MenuItem icon={Pencil} onSelect={onRename}>
                    Renommer
                  </MenuItem>
                  <MenuItem
                    icon={SmilePlus}
                    onSelect={() => {
                      nextPanel.current = "icon";
                    }}
                  >
                    {page.icon ? "Changer l'icône…" : "Ajouter une icône…"}
                  </MenuItem>
                  {tagPicker && (
                    <MenuItem
                      icon={Tag}
                      onSelect={() => {
                        nextPanel.current = "tags";
                      }}
                    >
                      Tags…
                    </MenuItem>
                  )}
                  <MenuSeparator />
                  <MenuItem icon={Trash2} danger onSelect={onTrash}>
                    Mettre à la corbeille
                  </MenuItem>
                </MenuContent>
              </Menu>
              <button
                type="button"
                tabIndex={-1}
                aria-label={
                  database
                    ? `Nouvelle ligne dans ${label}`
                    : folder
                      ? `Nouvelle page dans ${label}`
                      : `Ajouter une sous-page à ${label}`
                }
                title={
                  database
                    ? "Nouvelle ligne"
                    : folder
                      ? "Nouvelle page dans ce dossier"
                      : "Ajouter une sous-page"
                }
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
      </PopoverAnchor>
      {panel === "tags" && tagPicker && (
        <PopoverContent
          side="right"
          onClick={(event) => event.stopPropagation()}
          onKeyDown={(event) => event.stopPropagation()}
          aria-label={`Tags de ${label}`}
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
          aria-label={`Icône de ${label}`}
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
