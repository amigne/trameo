/**
 * A whiteboard inside a page (ADR 0029): a new whiteboard created here ("/whiteboard") or
 * an existing one ("/linked-whiteboard"). The block stores the whiteboard id and the height
 * of the canvas; the application draws it (`WhiteboardHost`).
 */
import { mergeAttributes, Node } from "@tiptap/core";
import { type NodeViewProps, NodeViewWrapper, ReactNodeViewRenderer } from "@tiptap/react";
import { type BlockDefinition, IconGlyph, useEditable, whiteboardHostOf } from "@trameo/editor";
import { PenTool } from "lucide-react";
import { useRef, useState } from "react";
import { msg, t } from "./i18n.ts";
import { pageHref } from "./pagelink.tsx";

export const DEFAULT_WHITEBOARD_HEIGHT = 480;
const MIN_HEIGHT = 200;
const MAX_HEIGHT = 2000;

function textOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

function heightOf(value: unknown): number {
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n)
    ? Math.min(MAX_HEIGHT, Math.max(MIN_HEIGHT, Math.round(n)))
    : DEFAULT_WHITEBOARD_HEIGHT;
}

/** Choice of the whiteboard shown by a block inserted with "/linked-whiteboard". */
function WhiteboardPicker({
  editor,
  onPick,
}: {
  editor: NodeViewProps["editor"];
  onPick: (id: string) => void;
}) {
  const host = whiteboardHostOf(editor);
  const [query, setQuery] = useState("");
  const found = host?.search(query, 8) ?? [];
  return (
    <div className="trameo-database-picker">
      <div className="trameo-database-picker-title">
        <PenTool size={16} aria-hidden />
        {t("Existing whiteboard")}
      </div>
      <input
        aria-label={t("Search a whiteboard")}
        placeholder={t("Search a whiteboard…")}
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        className="trameo-database-picker-input"
      />
      {/* biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists */}
      <ul role="list" aria-label={t("Whiteboards of the workspace")}>
        {found.map((board) => (
          <li key={board.id}>
            <button
              type="button"
              className="trameo-database-picker-item"
              onClick={() => onPick(board.id)}
            >
              {board.icon ? (
                <IconGlyph icon={board.icon} size={14} />
              ) : (
                <PenTool size={14} aria-hidden />
              )}
              <span>{board.title}</span>
            </button>
          </li>
        ))}
        {found.length === 0 && (
          <li className="trameo-database-picker-empty">{t("No whiteboard.")}</li>
        )}
      </ul>
    </div>
  );
}

/** Bottom edge of the canvas, dragged to change its height. */
function HeightHandle({ height, onChange }: { height: number; onChange: (h: number) => void }) {
  const start = useRef<{ y: number; height: number } | null>(null);
  const [preview, setPreview] = useState<number | null>(null);
  return (
    // biome-ignore lint/a11y/useSemanticElements: a focusable splitter, which <hr> cannot be
    <div
      role="separator"
      aria-orientation="horizontal"
      aria-label={t("Height of the whiteboard")}
      aria-valuenow={preview ?? height}
      aria-valuemin={MIN_HEIGHT}
      aria-valuemax={MAX_HEIGHT}
      tabIndex={0}
      className="trameo-whiteboard-handle"
      onPointerDown={(event) => {
        start.current = { y: event.clientY, height };
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        if (start.current)
          setPreview(heightOf(start.current.height + event.clientY - start.current.y));
      }}
      onPointerUp={() => {
        if (preview !== null) onChange(preview);
        start.current = null;
        setPreview(null);
      }}
      onKeyDown={(event) => {
        if (event.key === "ArrowDown") onChange(heightOf(height + 40));
        else if (event.key === "ArrowUp") onChange(heightOf(height - 40));
        else return;
        event.preventDefault();
      }}
      style={preview !== null ? { transform: `translateY(${preview - height}px)` } : undefined}
    />
  );
}

function WhiteboardViewNode({ editor, node, updateAttributes, selected }: NodeViewProps) {
  const host = whiteboardHostOf(editor);
  const whiteboardId = textOf(node.attrs.whiteboardId);
  const height = heightOf(node.attrs.height);
  const editable = useEditable(editor);
  let body: React.ReactNode;
  if (!host) {
    body = <p className="trameo-database-missing">{t("Whiteboard (not shown here).")}</p>;
  } else if (!whiteboardId) {
    body = editable ? (
      <WhiteboardPicker editor={editor} onPick={(id) => updateAttributes({ whiteboardId: id })} />
    ) : (
      <p className="trameo-database-missing">{t("No whiteboard chosen.")}</p>
    );
  } else if (!host.get(whiteboardId)) {
    body = (
      <p className="trameo-database-missing">
        {t("This whiteboard no longer exists, or it is in the trash.")}
      </p>
    );
  } else {
    const Embed = host.Embed;
    body = (
      <>
        <Embed whiteboardId={whiteboardId} height={height} editable={editable} />
        {editable && (
          <HeightHandle height={height} onChange={(h) => updateAttributes({ height: h })} />
        )}
      </>
    );
  }
  return (
    <NodeViewWrapper
      className="trameo-whiteboard-view"
      data-selected={selected || undefined}
      contentEditable={false}
    >
      {body}
    </NodeViewWrapper>
  );
}

export const WhiteboardView = Node.create({
  name: "whiteboardView",
  group: "block",
  atom: true,
  selectable: true,
  // Not draggable as a whole: a drag inside the canvas would start moving the block (the
  // browser's drag and drop) instead of drawing. The block moves with its side handle.
  draggable: false,
  addAttributes() {
    return {
      whiteboardId: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-whiteboard-id"),
        renderHTML: (attrs) =>
          attrs.whiteboardId ? { "data-whiteboard-id": attrs.whiteboardId } : {},
      },
      height: {
        default: DEFAULT_WHITEBOARD_HEIGHT,
        parseHTML: (el) => heightOf(el.getAttribute("data-height")),
        renderHTML: (attrs) => ({ "data-height": String(attrs.height) }),
      },
    };
  },
  parseHTML: () => [{ tag: "div[data-whiteboard-view]" }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes(HTMLAttributes, {
      "data-whiteboard-view": "",
      class: "trameo-whiteboard-view",
    }),
  ],
  // The canvas handles its own events (pointer, keyboard, clipboard).
  addNodeView: () => ReactNodeViewRenderer(WhiteboardViewNode, { stopEvent: () => true }),
});

export const whiteboardView: BlockDefinition = {
  type: "whiteboardView",
  version: 1,
  extensions: [WhiteboardView],
  // A link to the whiteboard: its drawing has no Markdown form.
  toMarkdown: (node, ctx) => {
    const id = textOf(node.attrs?.whiteboardId);
    if (!id) return "";
    const title = ctx.pageTitle(id) ?? t("Whiteboard");
    return `[${ctx.escape(title)}](${pageHref(id, null)})`;
  },
  plainText: () => "",
  slash: [
    {
      id: "whiteboard",
      command: "whiteboard",
      title: msg("Whiteboard"),
      description: msg("A new whiteboard in this page"),
      keywords: [msg("whiteboard"), msg("canvas"), msg("drawing"), "edgeless", "excalidraw"],
      icon: PenTool,
      group: msg("Other blocks"),
      isAvailable: (editor) => whiteboardHostOf(editor) !== null && editor.isEditable,
      run: (editor, range) => {
        const id = whiteboardHostOf(editor)?.create() ?? null;
        if (!id) return;
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent({ type: "whiteboardView", attrs: { whiteboardId: id } })
          .run();
      },
    },
    {
      id: "linked-whiteboard",
      command: "linked-whiteboard",
      title: msg("Existing whiteboard"),
      description: msg("A whiteboard of the workspace, shown in this page"),
      keywords: [msg("whiteboard"), msg("link"), msg("canvas")],
      icon: PenTool,
      group: msg("Other blocks"),
      isAvailable: (editor) => whiteboardHostOf(editor) !== null && editor.isEditable,
      run: (editor, range) =>
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent({ type: "whiteboardView", attrs: { whiteboardId: null } })
          .run(),
    },
  ],
};
