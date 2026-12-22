/**
 * A view of a database inside a page (#17, slice 5): a new database created here
 * ("/database") or a view of an existing one ("/linked-database"). The block stores the
 * database id and the view shown, and may hold views of its own (#439); the application
 * draws it (`DatabaseHost`).
 */
import { mergeAttributes, Node } from "@tiptap/core";
import { type NodeViewProps, NodeViewWrapper } from "@tiptap/react";
import {
  type BlockDefinition,
  databaseHostOf,
  ensureBlockId,
  IconGlyph,
  nodeView,
  pageDocOf,
  useEditable,
} from "@trameo/editor";
import { ChartColumn, Table2 } from "lucide-react";
import { useEffect, useState } from "react";
import { textOf } from "./attrs.ts";
import { msg, t } from "./i18n.ts";
import { pageHref } from "./pagelink.tsx";

function viewsOf(value: unknown): Readonly<Record<string, unknown>> | null {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

function parseViews(raw: string | null): Readonly<Record<string, unknown>> | null {
  if (!raw) return null;
  try {
    return viewsOf(JSON.parse(raw));
  } catch {
    return null;
  }
}

/** Choice of the database shown by a block inserted with "/linked-database". */
function DatabasePicker({
  editor,
  onPick,
}: {
  editor: NodeViewProps["editor"];
  onPick: (id: string) => void;
}) {
  const host = databaseHostOf(editor);
  const [query, setQuery] = useState("");
  const found = host?.search(query, 8) ?? [];
  return (
    <div className="trameo-database-picker">
      <div className="trameo-database-picker-title">
        <Table2 size={16} aria-hidden />
        {t("View of a database")}
      </div>
      <input
        aria-label={t("Search a database")}
        placeholder={t("Search a database…")}
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        className="trameo-database-picker-input"
      />
      {/* biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists */}
      <ul role="list" aria-label={t("Databases of the workspace")}>
        {found.map((db) => (
          <li key={db.id}>
            <button
              type="button"
              className="trameo-database-picker-item"
              onClick={() => onPick(db.id)}
            >
              {db.icon ? <IconGlyph icon={db.icon} size={14} /> : <Table2 size={14} aria-hidden />}
              <span>{db.title}</span>
            </button>
          </li>
        ))}
        {found.length === 0 && (
          <li className="trameo-database-picker-empty">{t("No database.")}</li>
        )}
      </ul>
    </div>
  );
}

function DatabaseViewNode({ editor, node, getPos, updateAttributes, selected }: NodeViewProps) {
  const host = databaseHostOf(editor);
  const databaseId = textOf(node.attrs.databaseId);
  const viewId = textOf(node.attrs.viewId);
  const blockId = textOf(node.attrs.blockId);
  const ownViews = node.attrs.ownViews === true;
  const editable = useEditable(editor);
  // Own views are kept in the page under the block's id (#451): the block gets one.
  useEffect(() => {
    if (!editable || !ownViews || blockId) return;
    const pos = getPos();
    if (typeof pos === "number") ensureBlockId(editor, pos);
  }, [editable, ownViews, blockId, editor, getPos]);
  let body: React.ReactNode;
  if (!host) {
    body = <p className="trameo-database-missing">{t("Database (not shown here).")}</p>;
  } else if (!databaseId) {
    body = editable ? (
      <DatabasePicker
        editor={editor}
        // A view of an existing database starts with views of its own (#439).
        onPick={(id) => updateAttributes({ databaseId: id, ownViews: true })}
      />
    ) : (
      <p className="trameo-database-missing">{t("No database chosen.")}</p>
    );
  } else if (!host.get(databaseId)) {
    body = (
      <p className="trameo-database-missing">
        {t("This database no longer exists, or it is in the trash.")}
      </p>
    );
  } else {
    const Embed = host.Embed;
    body = (
      <Embed
        databaseId={databaseId}
        viewId={viewId}
        editable={editable}
        onViewChange={(id) => {
          if (editable) updateAttributes({ viewId: id });
        }}
        ownViews={ownViews}
        views={viewsOf(node.attrs.views)}
        pageDoc={pageDocOf(editor)}
        blockId={blockId}
        onBlockChange={(change) => {
          if (editable) updateAttributes(change);
        }}
      />
    );
  }
  return (
    <NodeViewWrapper
      className="trameo-database-view"
      data-selected={selected || undefined}
      contentEditable={false}
    >
      {body}
    </NodeViewWrapper>
  );
}

const DatabaseView = Node.create({
  name: "databaseView",
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  addAttributes() {
    return {
      databaseId: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-database-id"),
        renderHTML: (attrs) => (attrs.databaseId ? { "data-database-id": attrs.databaseId } : {}),
      },
      viewId: {
        default: null,
        parseHTML: (el) => el.getAttribute("data-view-id"),
        renderHTML: (attrs) => (attrs.viewId ? { "data-view-id": attrs.viewId } : {}),
      },
      // Views of the block itself (#439): its own tabs, filters, sorts and columns.
      ownViews: {
        default: false,
        parseHTML: (el) => el.getAttribute("data-own-views") === "true",
        renderHTML: (attrs) => (attrs.ownViews ? { "data-own-views": "true" } : {}),
      },
      views: {
        default: null,
        parseHTML: (el) => parseViews(el.getAttribute("data-views")),
        renderHTML: (attrs) => (attrs.views ? { "data-views": JSON.stringify(attrs.views) } : {}),
      },
    };
  },
  parseHTML: () => [{ tag: "div[data-database-view]" }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes(HTMLAttributes, { "data-database-view": "", class: "trameo-database-view" }),
  ],
  // The view inside handles its own events (inputs, menus, drag of cards).
  addNodeView: () => nodeView(DatabaseViewNode, { stopEvent: () => true }),
});

export const databaseView: BlockDefinition = {
  type: "databaseView",
  version: 1,
  extensions: [DatabaseView],
  // A link to the database page: its rows are pages of their own.
  toMarkdown: (node, ctx) => {
    const id = textOf(node.attrs?.databaseId);
    if (!id) return "";
    const title = ctx.pageTitle(id) ?? t("Database");
    return `[${ctx.escape(title)}](${pageHref(id, null)})`;
  },
  plainText: () => "",
  slash: [
    {
      id: "database",
      command: "database",
      title: msg("Database"),
      description: msg("A new database in this page"),
      keywords: [msg("database"), msg("table"), msg("data"), "kanban", "notion"],
      icon: Table2,
      group: msg("Other blocks"),
      isAvailable: (editor) => databaseHostOf(editor)?.create !== undefined && editor.isEditable,
      run: (editor, range) => {
        const id = databaseHostOf(editor)?.create() ?? null;
        if (!id) return;
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent({ type: "databaseView", attrs: { databaseId: id } })
          .run();
      },
    },
    {
      id: "linked-database",
      command: "linked-database",
      title: msg("View of a database"),
      description: msg("An existing database of the workspace"),
      keywords: [msg("linked view"), msg("database"), msg("link"), msg("view")],
      icon: Table2,
      group: msg("Other blocks"),
      isAvailable: (editor) => databaseHostOf(editor) !== null && editor.isEditable,
      run: (editor, range) =>
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent({ type: "databaseView", attrs: { databaseId: null } })
          .run(),
    },
    {
      // A chart of a database (#103): a view of a database whose own view is a chart.
      id: "chart",
      command: "chart",
      title: msg("Chart"),
      description: msg("Bars, lines, a pie or a key figure from a database"),
      keywords: [msg("chart"), msg("graph"), msg("dashboard"), msg("pie"), msg("bars")],
      icon: ChartColumn,
      group: msg("Other blocks"),
      isAvailable: (editor) => databaseHostOf(editor) !== null && editor.isEditable,
      run: (editor, range) =>
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent({
            type: "databaseView",
            attrs: {
              databaseId: null,
              ownViews: true,
              views: { [crypto.randomUUID()]: { type: "chart", name: t("Chart"), order: "a0" } },
            },
          })
          .run(),
    },
  ],
};
