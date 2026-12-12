/**
 * Synced block (ADR 0028): a content shown in several places, edited from any of them.
 * The block stores the id of its content (`syncId`), a document of its own; the
 * application draws an editor of it inside the block (`SyncedHost`). Copying the block
 * and pasting it elsewhere shows the same content there.
 */
import { mergeAttributes, Node } from "@tiptap/core";
import { type NodeViewProps, NodeViewWrapper, ReactNodeViewRenderer } from "@tiptap/react";
import {
  type BlockDefinition,
  canTurnIntoSynced,
  IconGlyph,
  SYNC_ATTR,
  SYNCED_BLOCK,
  type SyncedLocation,
  syncedHostOf,
  type ToolbarItem,
  turnIntoSynced,
  useEditable,
} from "@trameo/editor";
import { Copy, FileText, MapPin, RefreshCw, Unlink } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { copyHtml } from "./clipboard.ts";
import { msg, t } from "./i18n.ts";

function textOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

type Locations =
  | { state: "loading" }
  | { state: "failed" }
  | { state: "ready"; items: readonly SyncedLocation[] };

function LocationList({
  locations,
  onOpen,
}: {
  locations: Locations;
  onOpen: (pageId: string) => void;
}) {
  if (locations.state === "loading") {
    return <p className="trameo-synced-note">{t("Loading…")}</p>;
  }
  if (locations.state === "failed") {
    return (
      <p className="trameo-synced-note">{t("The places of this block cannot be read offline.")}</p>
    );
  }
  if (locations.items.length === 0) {
    return <p className="trameo-synced-note">{t("Shown nowhere else yet.")}</p>;
  }
  return (
    // biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists
    <ul role="list" aria-label={t("Places of this synced block")}>
      {locations.items.map((item) => (
        <li key={item.pageId}>
          <button
            type="button"
            className="trameo-synced-location"
            onClick={() => onOpen(item.pageId)}
          >
            {item.icon ? <IconGlyph icon={item.icon} size={14} /> : <FileText size={14} />}
            <span>{item.title}</span>
            {item.trashed && <span className="trameo-synced-trashed">{t("In the trash")}</span>}
          </button>
        </li>
      ))}
    </ul>
  );
}

function SyncedBlockNode({ editor, node, getPos, selected }: NodeViewProps) {
  const host = syncedHostOf(editor);
  const syncId = textOf(node.attrs[SYNC_ATTR]);
  const editable = useEditable(editor);
  const [locations, setLocations] = useState<Locations | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(
    () => () => {
      alive.current = false;
    },
    [],
  );

  const range = () => {
    const pos = getPos();
    return typeof pos === "number" ? { from: pos, to: pos + node.nodeSize } : null;
  };

  // A notice goes away after a while.
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => alive.current && setNotice(null), 5000);
    return () => window.clearTimeout(timer);
  }, [notice]);

  /**
   * Copies the block as the editor would (HTML with its slice): pasted in a page of the
   * workspace, it shows the same content there. Written directly: the focus is still on
   * the button, so a "copy" command would not reach the editor.
   */
  const copy = async () => {
    const at = range();
    if (!at) return;
    const { dom, text } = editor.view.serializeForClipboard(editor.state.doc.slice(at.from, at.to));
    if (await copyHtml(dom.innerHTML, text || t("Synced block"))) {
      if (alive.current) setNotice(t("Copied: paste it anywhere to show this block there too."));
      return;
    }
    // Clipboard refused: the block stays selected, for the usual copy shortcut.
    editor.chain().focus().setNodeSelection(at.from).run();
    if (alive.current) setNotice(t("Press Ctrl+C (⌘C) to copy the selected block."));
  };

  const showLocations = () => {
    if (!host || !syncId) return;
    if (locations) {
      setLocations(null);
      return;
    }
    setLocations({ state: "loading" });
    host.locations(syncId).then(
      (items) => alive.current && setLocations({ state: "ready", items }),
      () => alive.current && setLocations({ state: "failed" }),
    );
  };

  /** Turns this copy into ordinary blocks; the other places keep the synced content. */
  const detach = async () => {
    if (!host || !syncId) return;
    const content = await host.read(syncId);
    const at = range();
    if (!at || content === null) {
      if (alive.current) setNotice(t("The content of this block is not available yet."));
      return;
    }
    editor
      .chain()
      .focus()
      .insertContentAt(at, content.length > 0 ? content : [{ type: "paragraph" }])
      .run();
  };

  let body: React.ReactNode;
  if (!host) {
    body = <p className="trameo-synced-missing">{t("Synced block (not shown here).")}</p>;
  } else if (!syncId) {
    body = <p className="trameo-synced-missing">{t("Empty synced block.")}</p>;
  } else if (host.removed?.(syncId)) {
    body = (
      <p className="trameo-synced-missing">
        {t("The content of this synced block was removed: no page had shown it for a long time.")}
      </p>
    );
  } else if (!host.known(syncId)) {
    body = (
      <p className="trameo-synced-missing">
        {t("This synced block belongs to another workspace and is not shown here.")}
      </p>
    );
  } else if (host.ancestors.includes(syncId)) {
    body = (
      <p className="trameo-synced-missing">{t("This synced block is shown inside itself.")}</p>
    );
  } else {
    const Embed = host.Embed;
    body = <Embed parent={editor} syncId={syncId} editable={editable} ancestors={host.ancestors} />;
  }
  const usable = host !== null && syncId !== null && host.known(syncId);

  return (
    <NodeViewWrapper
      className="trameo-synced"
      data-selected={selected || undefined}
      contentEditable={false}
    >
      <div className="trameo-synced-bar">
        <span className="trameo-synced-label">
          <RefreshCw size={12} aria-hidden />
          {t("Synced block")}
        </span>
        {usable && (
          <>
            <button
              type="button"
              className="trameo-synced-button"
              onClick={() => void copy()}
              title={t("Copy and sync")}
            >
              <Copy size={13} aria-hidden />
              <span>{t("Copy and sync")}</span>
            </button>
            <button
              type="button"
              className="trameo-synced-button"
              aria-expanded={locations !== null}
              onClick={showLocations}
              title={t("Show the other places")}
            >
              <MapPin size={13} aria-hidden />
              <span>{t("Other places")}</span>
            </button>
          </>
        )}
        {usable && editable && (
          <button
            type="button"
            className="trameo-synced-button"
            onClick={() => void detach()}
            title={t("Turn this copy into ordinary blocks; the other places stay synced")}
          >
            <Unlink size={13} aria-hidden />
            <span>{t("Detach this copy")}</span>
          </button>
        )}
      </div>
      {locations && host && (
        <div className="trameo-synced-popover">
          <LocationList locations={locations} onOpen={(pageId) => host.open(pageId)} />
        </div>
      )}
      <div className="trameo-synced-body">{body}</div>
      {notice && (
        <p className="trameo-synced-note" role="status">
          {notice}
        </p>
      )}
    </NodeViewWrapper>
  );
}

export const SyncedBlock = Node.create({
  name: SYNCED_BLOCK,
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  addAttributes() {
    return {
      [SYNC_ATTR]: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-sync-id"),
        renderHTML: (attrs) => (attrs[SYNC_ATTR] ? { "data-sync-id": attrs[SYNC_ATTR] } : {}),
      },
    };
  },
  parseHTML: () => [{ tag: "div[data-synced-block]" }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes(HTMLAttributes, { "data-synced-block": "", class: "trameo-synced" }),
  ],
  // The editor inside handles its own events (typing, selection, menus).
  addNodeView: () => ReactNodeViewRenderer(SyncedBlockNode, { stopEvent: () => true }),
});

export const syncedBlock: BlockDefinition = {
  type: SYNCED_BLOCK,
  version: 1,
  extensions: [SyncedBlock],
  // The content once expanded (`expandSynced`): nothing otherwise, like the server.
  toMarkdown: (node, ctx) => ctx.blocks(node.content),
  slash: [
    {
      id: "synced",
      command: "synced",
      title: msg("Synced block"),
      description: msg("Content shown in several places, edited from any of them"),
      keywords: [msg("synced"), msg("sync"), msg("shared"), msg("reuse"), "transclusion"],
      icon: RefreshCw,
      group: msg("Other blocks"),
      isAvailable: (editor) => syncedHostOf(editor)?.create !== undefined && editor.isEditable,
      run: (editor, range) => {
        const id = syncedHostOf(editor)?.create() ?? null;
        if (!id) return;
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent({ type: SYNCED_BLOCK, attrs: { [SYNC_ATTR]: id } })
          .run();
      },
    },
  ],
};

/** "Turn into synced block" (#34), on selected text or on blocks selected with the handle. */
export const turnIntoSyncedToolbar: ToolbarItem = {
  id: "turn-into-synced",
  title: msg("Turn into synced block"),
  icon: RefreshCw,
  blocks: true,
  isActive: () => false,
  isAvailable: canTurnIntoSynced,
  run: (editor) => void turnIntoSynced(editor),
};
