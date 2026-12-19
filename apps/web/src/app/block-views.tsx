/**
 * Views of a database block (#439). A block of a page may show views of its own instead of
 * the database's: they are kept as JSON in the block and loaded here into a document of
 * their own, so that the view bar, the table and the other views change them as they
 * change the database's views. Rows, values and columns stay those of the database.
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
import { copyView, exportViews, firstViewJSON, importViews, readViews } from "@trameo/workspace";
import { Copy, Layers, Save } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import * as Y from "yjs";
import { useViews } from "./DatabaseViewBar.tsx";
import { t } from "./i18n.ts";
import { notify } from "./toasts.tsx";

/** Origin of the changes loaded from the block: they are not written back to it. */
const FROM_BLOCK = Symbol("block");

/**
 * The document holding the block's own views, kept in step with the block: loaded again
 * when the block changes (another device), written to the block when a view changes here.
 * Null when the block shows the database's views.
 */
export function useBlockViews(
  own: boolean,
  views: Readonly<Record<string, unknown>> | null,
  onChange: (views: Record<string, unknown>) => void,
): Y.Doc | null {
  const doc = useMemo(() => new Y.Doc(), []);
  useEffect(() => () => doc.destroy(), [doc]);
  const change = useRef(onChange);
  change.current = onChange;
  const key = views ? JSON.stringify(views) : "";
  // biome-ignore lint/correctness/useExhaustiveDependencies: `key` describes the views.
  useMemo(() => {
    if (JSON.stringify(exportViews(doc)) !== (key || "{}")) importViews(doc, views, FROM_BLOCK);
  }, [doc, key]);
  useEffect(() => {
    const write = (_update: Uint8Array, origin: unknown) => {
      if (origin !== FROM_BLOCK) change.current(exportViews(doc));
    };
    doc.on("update", write);
    return () => doc.off("update", write);
  }, [doc]);
  return own ? doc : null;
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
