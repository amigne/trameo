/**
 * Whiteboards inside a page (ADR 0029): the block "whiteboardView" draws the canvas at the
 * height it stores, with the title of the whiteboard and "Open full screen".
 */
import { IconGlyph, type WhiteboardEmbedProps, type WhiteboardHost } from "@trameo/editor";
import { createWhiteboard, type PageRecord, WHITEBOARD_KIND } from "@trameo/workspace";
import { Maximize2, PenTool } from "lucide-react";
import { useMemo, useRef } from "react";
import { t } from "../i18n.ts";
import { navigateToPage } from "../navigation.ts";
import { pageLabel, useWorkspace } from "../workspace.tsx";
import { Whiteboard } from "./Whiteboard.tsx";

export function WhiteboardEmbed({ whiteboardId, height, editable }: WhiteboardEmbedProps) {
  const { tree } = useWorkspace();
  const record = tree.get(whiteboardId);
  if (!record) return null;
  const label = pageLabel(record.title);
  return (
    <div className="flex flex-col" data-whiteboard-embed={label}>
      <div className="mb-1 flex items-center gap-1">
        <button
          type="button"
          onClick={() => navigateToPage(whiteboardId)}
          className="flex w-fit items-center gap-1.5 rounded-md px-1 py-0.5 text-[16px] font-semibold hover:bg-bg-hover"
        >
          {record.icon ? (
            <IconGlyph icon={record.icon} size={18} />
          ) : (
            <PenTool className="size-4 text-fg-faint" aria-hidden />
          )}
          {label}
        </button>
        <button
          type="button"
          onClick={() => navigateToPage(whiteboardId)}
          className="ml-auto flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[12px] text-fg-muted hover:bg-bg-hover hover:text-fg"
        >
          <Maximize2 className="size-3.5" aria-hidden />
          {t("Open full screen")}
        </button>
      </div>
      <div className="overflow-hidden rounded-md border border-border" style={{ height }}>
        <Whiteboard whiteboardId={whiteboardId} editable={editable} />
      </div>
    </div>
  );
}

/** The whiteboards of the workspace, for the editor of a page. */
export function useWhiteboardHost(pageId: string, canCreate: boolean): WhiteboardHost | null {
  const { doc: root, tree } = useWorkspace();
  const current = useRef(tree);
  current.current = tree;
  const create = useRef(canCreate);
  create.current = canCreate;
  return useMemo(() => {
    if (!root) return null;
    const refOf = (record: PageRecord) => ({
      id: record.id,
      title: pageLabel(record.title),
      icon: record.icon,
    });
    const usable = (record: PageRecord | undefined): record is PageRecord =>
      record !== undefined &&
      record.kind === WHITEBOARD_KIND &&
      !current.current.isInTrash(record.id);
    return {
      Embed: WhiteboardEmbed,
      create: () => (create.current ? createWhiteboard(root, { parent: pageId }) : null),
      search(query, limit = 12) {
        const q = query.trim().toLowerCase();
        return [...current.current.pages.values()]
          .filter((r) => usable(r) && pageLabel(r.title).toLowerCase().includes(q))
          .slice(0, limit)
          .map(refOf);
      },
      get(id) {
        const record = current.current.get(id);
        return usable(record) ? refOf(record) : null;
      },
    } satisfies WhiteboardHost;
  }, [root, pageId]);
}
