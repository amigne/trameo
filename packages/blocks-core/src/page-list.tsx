/**
 * Lists computed when the page is shown (#93): the child pages of a page, the pages with a
 * tag or a property value, the pages changed last, the open tasks of the workspace. The
 * block stores its settings; the application draws the list live (`PageHost.List`). Reads
 * that do not compute it (exports, PDF, assistant) get it from the server, written into
 * the block as `items`.
 */
import { type Editor, mergeAttributes, Node, type Range } from "@tiptap/core";
import { type NodeViewProps, NodeViewWrapper } from "@tiptap/react";
import {
  type BlockDefinition,
  type MarkdownContext,
  nodeView,
  type PageListAttrs,
  pageHostOf,
  useEditable,
} from "@trameo/editor";
import { Clock, FileStack, ListChecks, Tags } from "lucide-react";
import { textOf } from "./attrs.ts";
import { msg, t } from "./i18n.ts";
import { pageHref } from "./pagelink.tsx";

const KINDS = ["children", "tagged", "recent", "tasks"] as const;
const DEFAULT_LIMIT = 10;

interface ListItem {
  readonly id: string;
  readonly title: string;
  readonly text?: string;
  readonly due?: string | null;
}

/** Items written into the block by the server (exports, PDF). */
function itemsOf(value: unknown): ListItem[] {
  if (!Array.isArray(value)) return [];
  return value.filter(
    (item): item is ListItem =>
      typeof item === "object" && item !== null && typeof (item as ListItem).id === "string",
  );
}

export function listAttrs(attrs: Record<string, unknown>): PageListAttrs {
  const list = textOf(attrs.list);
  const limit = Number(attrs.limit);
  return {
    list: (KINDS as readonly string[]).includes(list ?? "") ? (list as string) : "children",
    pageId: textOf(attrs.pageId),
    property: textOf(attrs.property),
    value: textOf(attrs.value),
    limit: Number.isFinite(limit) && limit >= 1 ? Math.min(100, Math.trunc(limit)) : DEFAULT_LIMIT,
  };
}

function StaticList({ items }: { items: readonly ListItem[] }) {
  if (items.length === 0) return <p className="trameo-page-list-empty">{t("Nothing to list.")}</p>;
  return (
    <ul className="trameo-page-list-items">
      {items.map((item, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: a page may hold several tasks.
        <li key={`${item.id}-${index}`} className="trameo-page-list-item">
          {item.text ? `${item.text} — ` : ""}
          <a href={pageHref(item.id, null)}>{item.title || t("Untitled")}</a>
        </li>
      ))}
    </ul>
  );
}

function PageListNode({ editor, node, updateAttributes, selected }: NodeViewProps) {
  const host = pageHostOf(editor);
  const editable = useEditable(editor);
  const List = host?.List;
  const attrs = listAttrs(node.attrs);
  return (
    <NodeViewWrapper
      className="trameo-page-list"
      data-list={attrs.list}
      data-selected={selected || undefined}
      contentEditable={false}
    >
      {List ? (
        <List
          attrs={attrs}
          here={host?.currentPage?.() ?? null}
          editable={editable}
          onChange={(change) => updateAttributes(change)}
        />
      ) : (
        <StaticList items={itemsOf(node.attrs.items)} />
      )}
    </NodeViewWrapper>
  );
}

const PageList = Node.create({
  name: "pageList",
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  addAttributes() {
    const text = (name: string, html: string) => ({
      default: null,
      parseHTML: (el: HTMLElement) => el.getAttribute(html),
      renderHTML: (attrs: Record<string, unknown>) =>
        attrs[name] ? { [html]: String(attrs[name]) } : {},
    });
    return {
      list: {
        default: "children",
        parseHTML: (el) => el.getAttribute("data-list") ?? "children",
        renderHTML: (attrs) => ({ "data-list": attrs.list }),
      },
      pageId: text("pageId", "data-page-id"),
      property: text("property", "data-property"),
      value: text("value", "data-value"),
      limit: {
        default: DEFAULT_LIMIT,
        parseHTML: (el) => Number(el.getAttribute("data-limit")) || DEFAULT_LIMIT,
        renderHTML: (attrs) => ({ "data-limit": String(attrs.limit) }),
      },
      // The list as written by the server for a read that does not compute it; never stored.
      items: { default: null, rendered: false },
    };
  },
  parseHTML: () => [{ tag: "div[data-page-list]" }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes(HTMLAttributes, { "data-page-list": "", class: "trameo-page-list" }),
  ],
  addNodeView: () => nodeView(PageListNode),
});

/** The list as written into the block by the server: links to the pages. */
function listMarkdown(items: readonly ListItem[], ctx: MarkdownContext): string {
  return items
    .map((item) => {
      const title = ctx.pageTitle(item.id) ?? (item.title || t("Untitled"));
      const link = `[${ctx.escape(title)}](${pageHref(item.id, null)})`;
      if (!item.text) return `- ${link}`;
      const due = typeof item.due === "string" && /^\d{4}-\d{2}-\d{2}$/.test(item.due);
      return `- ${ctx.escape(item.text)}${due ? ` 📅 ${item.due}` : ""} — ${link}`;
    })
    .join("\n");
}

function insert(list: (typeof KINDS)[number]) {
  return (editor: Editor, range: Range) =>
    editor
      .chain()
      .focus()
      .deleteRange(range)
      .insertContent([{ type: "pageList", attrs: { list } }, { type: "paragraph" }])
      .run();
}

export const pageList: BlockDefinition = {
  type: "pageList",
  version: 1,
  extensions: [PageList],
  toMarkdown: (node, ctx) => listMarkdown(itemsOf(node.attrs?.items), ctx),
  plainText: (node) =>
    itemsOf(node.attrs?.items)
      .map((item) => item.text || item.title)
      .join("\n"),
  slash: [
    {
      id: "child-pages",
      command: "subpages",
      title: msg("Child pages"),
      description: msg("The pages under this page, kept up to date"),
      keywords: [msg("child pages"), msg("subpages"), msg("children"), "macro"],
      icon: FileStack,
      group: msg("Lists of pages"),
      run: insert("children"),
    },
    {
      id: "tagged-pages",
      command: "tagged",
      title: msg("Pages by tag or property"),
      description: msg("The pages with a tag, or a property value"),
      keywords: [msg("tag"), msg("property"), msg("pages"), "macro"],
      icon: Tags,
      group: msg("Lists of pages"),
      run: insert("tagged"),
    },
    {
      id: "recent-pages",
      command: "recent",
      title: msg("Recent changes"),
      description: msg("The pages changed last"),
      keywords: [msg("recent"), msg("changes"), msg("edited"), msg("latest"), "macro"],
      icon: Clock,
      group: msg("Lists of pages"),
      run: insert("recent"),
    },
    {
      id: "open-tasks",
      command: "open-tasks",
      title: msg("Open tasks"),
      description: msg("The tasks not done yet, across the pages"),
      keywords: [msg("tasks"), msg("to do"), msg("todo"), "macro"],
      icon: ListChecks,
      group: msg("Lists of pages"),
      run: insert("tasks"),
    },
  ],
};
