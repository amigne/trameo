/**
 * Views of a database block (#439). A block of a page may show views of its own instead of
 * the database's. They are kept in the page document under the block's id, one key per
 * setting (#451), so that two people changing them at once both keep their change; they
 * are loaded here into a document of their own, so that the view bar, the table and the
 * other views change them as they change the database's views. Rows, values and columns
 * stay those of the database.
 */
import type { BlockViewsChange } from "@trameo/editor";
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuSub,
  MenuSubContent,
  MenuSubTrigger,
  MenuTrigger,
} from "@trameo/ui";
import {
  blockViewsOf,
  copyView,
  exportViews,
  firstViewJSON,
  importViews,
  readBlockViews,
  readViews,
  writeBlockViews,
} from "@trameo/workspace";
import { Copy, Layers, Save } from "lucide-react";
import { useEffect, useMemo, useRef, useSyncExternalStore } from "react";
import * as Y from "yjs";
import { useViews } from "./DatabaseViewBar.tsx";
import { t } from "./i18n.ts";
import { notify } from "./toasts.tsx";

/** Origin of the changes loaded from the page or the block: they are not written back. */
const LOADED = Symbol("loaded");

/** The block's views stored in the page, kept current (null: none there yet). */
function useStoredViews(
  page: Y.Doc | null,
  blockId: string | null,
): Record<string, Record<string, unknown>> | null {
  const views = useMemo(() => (page ? blockViewsOf(page) : null), [page]);
  const cache = useRef<{ key: string; value: Record<string, Record<string, unknown>> | null }>({
    key: "",
    value: null,
  });
  const read = () => {
    const value = page && blockId ? readBlockViews(page, blockId) : null;
    const key = JSON.stringify(value);
    if (key !== cache.current.key) cache.current = { key, value };
    return cache.current.value;
  };
  return useSyncExternalStore(
    (onChange) => {
      if (!views) return () => {};
      views.observeDeep(onChange);
      return () => views.unobserveDeep(onChange);
    },
    read,
    read,
  );
}

/**
 * The document holding the block's own views, kept in step with the page: loaded again
 * when they change there (another device), and written there, setting by setting, when a
 * view changes here. A block whose views are not in its page yet (made before #451, copied
 * from another page, created from a template) starts from the copy in the block. Each
 * change is also copied into the block, so that the views follow it when it is copied.
 * `doc` is null when the block shows the database's views; `stored` says whether the
 * block has views at all.
 */
export function useBlockViews({
  own,
  views,
  pageDoc,
  blockId,
  canWrite,
  onSnapshot,
}: {
  own: boolean;
  /** The copy in the block. */
  views: Readonly<Record<string, unknown>> | null;
  pageDoc: Y.Doc | null;
  blockId: string | null;
  canWrite: boolean;
  onSnapshot: (views: Record<string, unknown>) => void;
}): { doc: Y.Doc | null; hasViews: boolean } {
  const doc = useMemo(() => new Y.Doc(), []);
  useEffect(() => () => doc.destroy(), [doc]);
  const stored = useStoredViews(pageDoc, blockId);
  const source = stored ?? views;
  const key = source ? JSON.stringify(source) : "";
  // biome-ignore lint/correctness/useExhaustiveDependencies: `key` describes the views.
  useMemo(() => {
    if (JSON.stringify(exportViews(doc)) !== (key || "{}")) importViews(doc, source, LOADED);
  }, [doc, key]);
  const target = useRef({ pageDoc, blockId, canWrite, onSnapshot });
  target.current = { pageDoc, blockId, canWrite, onSnapshot };
  // Views of the block not in its page yet: the copy in the block becomes the reference.
  useEffect(() => {
    if (own && canWrite && pageDoc && blockId && stored === null && views) {
      writeBlockViews(pageDoc, blockId, views);
    }
  }, [own, canWrite, pageDoc, blockId, stored, views]);
  useEffect(() => {
    const write = (_update: Uint8Array, origin: unknown) => {
      if (origin === LOADED) return;
      const json = exportViews(doc);
      const { pageDoc: page, blockId: id, canWrite: allowed, onSnapshot: copy } = target.current;
      if (page && id && allowed) writeBlockViews(page, id, json);
      copy(json);
    };
    doc.on("update", write);
    return () => doc.off("update", write);
  }, [doc]);
  return { doc: own ? doc : null, hasViews: source !== null };
}

/**
 * The menu of a database block: its own views or the database's, and copies of a view
 * between them. Shown when the page can be edited.
 */
export function BlockViewsMenu({
  own,
  db,
  blockViews,
  viewId,
  canSaveToDatabase,
  onChange,
  onViewChange,
}: {
  own: boolean;
  db: Y.Doc | null;
  blockViews: Y.Doc | null;
  viewId: string | null;
  /** The database can be written to. */
  canSaveToDatabase: boolean;
  onChange: (change: BlockViewsChange) => void;
  onViewChange: (id: string) => void;
}) {
  const databaseViews = useViews(db);
  return (
    <Menu>
      <MenuTrigger asChild>
        <button
          type="button"
          aria-label={t("Views of the block")}
          title={t("Views of the block")}
          className="grid size-7 place-items-center rounded text-fg-faint hover:bg-bg-hover hover:text-fg"
        >
          <Layers className="size-4" />
        </button>
      </MenuTrigger>
      <MenuContent>
        <MenuLabel>{t("Views shown")}</MenuLabel>
        <MenuRadioGroup
          value={own ? "own" : "database"}
          onValueChange={(value) => onChange({ ownViews: value === "own" })}
        >
          <MenuRadioItem value="own">{t("Views of this block")}</MenuRadioItem>
          <MenuRadioItem value="database">{t("Views of the database")}</MenuRadioItem>
        </MenuRadioGroup>
        {own && blockViews && db && (
          <>
            <MenuSeparator />
            <MenuSub>
              <MenuSubTrigger icon={Copy}>{t("Copy a view of the database")}</MenuSubTrigger>
              <MenuSubContent>
                {databaseViews.map((view) => (
                  <MenuItem
                    key={view.id}
                    onSelect={() => {
                      const copy = copyView(db, view.id, blockViews);
                      if (copy) onViewChange(copy);
                    }}
                  >
                    {view.name}
                  </MenuItem>
                ))}
              </MenuSubContent>
            </MenuSub>
            {canSaveToDatabase && (
              <MenuItem
                icon={Save}
                onSelect={() => {
                  const shown = readViews(blockViews).find((v) => v.id === viewId)?.id;
                  const id = shown ?? readViews(blockViews)[0]?.id;
                  if (id && copyView(blockViews, id, db)) {
                    notify(t("The view was saved to the database."));
                  }
                }}
              >
                {t("Save the view to the database")}
              </MenuItem>
            )}
          </>
        )}
      </MenuContent>
    </Menu>
  );
}

/** The block's first own views: the first view of the database. */
export function startingViews(db: Y.Doc): Record<string, unknown> {
  return firstViewJSON(db);
}
