/**
 * Links to a page (ADR 0009): `[[` looks for a page or a database (#135) of the workspace,
 * `[[Page#heading` targets one of a page's headings. The link shows the page's current title and opens it on click.
 */
import { type Editor, mergeAttributes, Node, type Range } from "@tiptap/core";
import { Fragment, type Node as PMNode, type Schema, Slice } from "@tiptap/pm/model";
import {
  type EditorState,
  NodeSelection,
  Plugin,
  PluginKey,
  TextSelection,
} from "@tiptap/pm/state";
import type { EditorView } from "@tiptap/pm/view";
import { type NodeViewProps, NodeViewWrapper } from "@tiptap/react";
import Suggestion, { type SuggestionProps } from "@tiptap/suggestion";
import {
  type BlockDefinition,
  contextMenuPoint,
  IconGlyph,
  instancePageTarget,
  linkText,
  type MarkdownContext,
  type MenuHandle,
  nodeView,
  type PageHeading,
  type PageRef,
  pageHostOf,
  suggestionMenu,
  usePage,
  useSuggestionMenu,
} from "@trameo/editor";
import { FileSymlink, FileText, Hash, Table2 } from "lucide-react";
import { forwardRef } from "react";
import { textOf } from "./attrs.ts";
import { msg, t } from "./i18n.ts";

/** Characters that would cut a Markdown link, encoded as in an address. */
function hrefPart(text: string): string {
  return text.replace(/[\s()<>]/g, (c) =>
    c === " " ? "%20" : `%${c.charCodeAt(0).toString(16).toUpperCase().padStart(2, "0")}`,
  );
}

export function pageHref(pageId: string, anchor: string | null): string {
  return `/p/${hrefPart(pageId)}${anchor ? `#${hrefPart(anchor)}` : ""}`;
}

/** Readable anchor: "install-trameo" becomes "install trameo". */
function anchorLabel(anchor: string): string {
  return anchor.replace(/-/g, " ");
}

/** Icon of a page or database without an icon of its own. */
function KindIcon({ page, size }: { page: PageRef | null; size: number }) {
  if (page?.icon)
    return <IconGlyph icon={page.icon} size={size} strokeWidth={size > 14 ? 1.75 : 2} />;
  const Icon = page?.kind === "database" ? Table2 : FileText;
  return <Icon size={size} strokeWidth={size > 14 ? 1.75 : 2} />;
}

/** Shows the menu of a page link (#783); false when the browser's menu is to be shown. */
function showMenu(editor: Editor, node: PMNode, event: MouseEvent, link: Element): boolean {
  const pageId = textOf(node.attrs.pageId);
  const host = pageHostOf(editor);
  const at = contextMenuPoint(event, link);
  if (!pageId || !host?.menu || !at) return false;
  host.menu(pageId, textOf(node.attrs.anchor) || null, at);
  return true;
}

function PageLinkView({ node, editor, selected }: NodeViewProps) {
  const pageId = textOf(node.attrs.pageId);
  const anchor = textOf(node.attrs.anchor);
  const stored = textOf(node.attrs.title);
  const page = usePage(editor, pageId);
  const host = pageHostOf(editor);
  const missing = host !== null && page === null;
  const title = linkText(
    { label: textOf(node.attrs.label), alias: textOf(node.attrs.alias), title: stored },
    { title: page?.title ?? null, aliases: page ? (page.aliases ?? []) : null },
  );
  // A link shown under another name (an alias, #4) still tells which page it opens.
  const realTitle = page?.title ?? stored;

  const open = (newTab = false) => {
    if (pageId && host && !missing) host.open(pageId, anchor, { newTab });
  };

  return (
    <NodeViewWrapper
      as="span"
      className="trameo-page-link"
      data-missing={missing || undefined}
      data-trashed={page?.trashed || undefined}
      data-selected={selected || undefined}
    >
      <a
        href={pageId ? pageHref(pageId, anchor) : undefined}
        title={
          missing
            ? t("This page no longer exists, or you have no access to it")
            : page?.trashed
              ? t("Page in the trash")
              : realTitle && title !== realTitle
                ? t("Page “{{title}}”", { title: realTitle })
                : undefined
        }
        onClick={(event) => {
          // Shift: the browser's own new window.
          if (event.shiftKey || event.button !== 0) return;
          event.preventDefault();
          // Ctrl/⌘: a new tab of the application (#186).
          open(event.metaKey || event.ctrlKey);
        }}
        onAuxClick={(event) => {
          if (event.button !== 1) return;
          event.preventDefault();
          open(true);
        }}
        onContextMenu={(event) => {
          if (showMenu(editor, node, event.nativeEvent, event.currentTarget)) {
            event.preventDefault();
          }
        }}
      >
        <span className="trameo-page-link-icon" aria-hidden>
          <KindIcon page={page} size={14} />
        </span>
        <span className="trameo-page-link-title">{title}</span>
        {anchor && <span className="trameo-page-link-anchor"> › {anchorLabel(anchor)}</span>}
      </a>
    </NodeViewWrapper>
  );
}

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    pageLink: {
      /** Replaces `range` with a link to the chosen page (and anchor). */
      insertPageLink: (
        range: Range,
        attrs: { pageId: string; title: string; anchor?: string | null; alias?: string | null },
      ) => ReturnType;
    };
  }
}

type Item =
  | { kind: "page"; page: PageRef }
  | { kind: "heading"; page: PageRef; heading: PageHeading }
  | { kind: "empty"; message: string };

type MenuProps = SuggestionProps<Item, Item>;

/**
 * Where a suggested page is (#180): what it is (`lead`), then its parents, cut from the left
 * when long so that the closest ones stay readable; the whole path on hover.
 */
function Context({ lead, page }: { lead: string | null; page: PageRef }) {
  const path = page.path === undefined ? null : page.path || t("Top level of the workspace");
  const full = [lead, path].filter(Boolean).join(" · ");
  if (!full) return null;
  return (
    <span className="trameo-slash-description" title={full}>
      {lead && <span className="trameo-slash-lead">{lead}</span>}
      {lead && path && (
        <span className="trameo-slash-separator" aria-hidden>
          ·
        </span>
      )}
      {path && (
        <span className="trameo-slash-path">
          {/* The mark keeps the path in reading order inside its right-to-left box. */}
          {`\u200e${path}\u200e`}
        </span>
      )}
    </span>
  );
}

const PageMenu = forwardRef<MenuHandle, MenuProps>(function PageMenu(
  { items, command, query },
  ref,
) {
  const choices = items.filter((item) => item.kind !== "empty");
  const { active, setActive, list } = useSuggestionMenu(choices, query, command, ref);

  const empty = items.find((item) => item.kind === "empty");
  if (choices.length === 0) {
    return (
      <div className="trameo-slash trameo-slash-empty">
        {empty?.kind === "empty" ? empty.message : t("No page")}
      </div>
    );
  }
  return (
    <div ref={list} className="trameo-slash" role="listbox" aria-label={t("Link a page")}>
      <div className="trameo-slash-group">
        {choices[0]?.kind === "heading"
          ? t("Headings of the page")
          : choices.some((item) => item.kind === "page" && item.page.kind === "database")
            ? t("Pages and databases")
            : t("Pages")}
      </div>
      {choices.map((item, index) => {
        const key = item.kind === "heading" ? `${item.page.id}#${item.heading.anchor}` : "";
        return (
          <div
            key={
              item.kind === "page" ? `${item.page.id}:${item.page.alias ?? ""}` : `${key}-${index}`
            }
            role="option"
            tabIndex={-1}
            data-index={index}
            aria-selected={index === active}
            className="trameo-slash-item"
            onMouseEnter={() => setActive(index)}
            onMouseDown={(event) => {
              event.preventDefault();
              command(item);
            }}
          >
            <span className="trameo-slash-icon">
              {item.kind === "heading" ? (
                <Hash size={16} strokeWidth={1.75} />
              ) : item.kind === "page" ? (
                <KindIcon page={item.page} size={16} />
              ) : null}
            </span>
            <span className="trameo-slash-text">
              {item.kind === "heading" ? (
                <>
                  <span className="trameo-slash-title">{item.heading.text}</span>
                  <Context
                    lead={`${t("Heading {{level}} ·", { level: item.heading.level })} ${
                      item.page.alias ?? item.page.title
                    }`}
                    page={item.page}
                  />
                </>
              ) : item.kind === "page" && item.page.alias ? (
                <>
                  <span className="trameo-slash-title">{item.page.alias}</span>
                  <Context
                    lead={t("Alias of “{{title}}”", { title: item.page.title })}
                    page={item.page}
                  />
                </>
              ) : item.kind === "page" ? (
                <>
                  <span className="trameo-slash-title">{item.page.title}</span>
                  <Context
                    lead={item.page.kind === "database" ? t("Database") : null}
                    page={item.page}
                  />
                </>
              ) : null}
            </span>
          </div>
        );
      })}
      {choices.some((item) => item.kind === "page" && item.page.kind !== "database") && (
        <div className="trameo-slash-footer">{t("Type “#” to aim at a heading")}</div>
      )}
    </div>
  );
});

const pageLinkKey = new PluginKey("trameoPageLink");
const pageLinkPasteKey = new PluginKey("trameoPageLinkPaste");

interface Titles {
  get(id: string): { title: string } | null;
}

/**
 * A pasted address that points at a page of this instance becomes a page link (#782): a
 * link mark whose target is a page, or a lone pasted address (its whole text is the URL).
 */
function pastedPageLink(node: PMNode, schema: Schema, host: Titles | null): PMNode | null {
  if (!node.isText || !node.text) return null;
  const link = node.marks.find((mark) => mark.type.name === "link");
  const text = node.text.trim();
  const href = link
    ? String(link.attrs.href ?? "")
    : text === node.text && !/\s/.test(text)
      ? text
      : "";
  const target = href ? instancePageTarget(href) : null;
  const type = schema.nodes.pageLink;
  if (!target || !type) return null;
  return type.create({
    pageId: target.id,
    anchor: target.anchor,
    title: host?.get(target.id)?.title ?? null,
  });
}

/** Rewrites, in a pasted fragment, the addresses of this instance into page links (#782). */
export function convertPastedLinks(
  fragment: Fragment,
  schema: Schema,
  host: Titles | null,
): Fragment {
  const out: PMNode[] = [];
  fragment.forEach((node) => {
    const replaced = pastedPageLink(node, schema, host);
    if (replaced) out.push(replaced);
    else if (node.content.size) out.push(node.copy(convertPastedLinks(node.content, schema, host)));
    else out.push(node);
  });
  return Fragment.fromArray(out);
}

/** Whether what is typed or pasted at the selection goes into code: a block, or inline code. */
function inCode({ schema, selection, storedMarks, doc }: EditorState): boolean {
  const { $from, from, to, empty } = selection;
  if ($from.parent.type.spec.code) return true;
  const code = schema.marks.code;
  if (!code) return false;
  if (empty) return !!code.isInSet(storedMarks ?? $from.marks());
  return doc.rangeHasMark(from, to, code);
}

/**
 * A page link alone, pasted over words: these words become its text (#966), as they become a
 * link when the address is that of another site.
 */
function linkSelection(view: EditorView, slice: Slice): boolean {
  const { doc, selection, tr } = view.state;
  if (!(selection instanceof TextSelection) || selection.empty) return false;
  let link: PMNode | null = slice.content.childCount === 1 ? slice.content.firstChild : null;
  if (link?.isTextblock) link = link.childCount === 1 ? link.firstChild : null;
  if (link?.type.name !== "pageLink" || !selection.$from.sameParent(selection.$to)) return false;
  const label = doc.textBetween(selection.from, selection.to).trim();
  // A mention or an image has no text: it is replaced, as by any other paste.
  if (!label) return false;
  view.dispatch(
    tr
      .replaceSelectionWith(link.type.create({ ...link.attrs, label }), false)
      .setMeta("paste", true)
      .scrollIntoView(),
  );
  return true;
}

/**
 * How `[[` is recognised. Any character may come right before it, as in `(see [[` or
 * `foo[[` (#533): `[[` hardly appears in ordinary text. The `@` mention keeps the default
 * rule, so that an e-mail address does not open its menu.
 */
export const pageLinkTrigger = { char: "[[", allowSpaces: true, allowedPrefixes: null } as const;

/** `[[` opens the page search outside code only: neither in a code block nor in inline code. */
export function pageLinkAllowed(state: EditorState, range: Range): boolean {
  const $from = state.doc.resolve(range.from);
  if ($from.parent.type.spec.code === true) return false;
  const code = state.schema.marks.code;
  // Typed inside inline code, the `[[` carries the mark.
  return !code || !state.doc.rangeHasMark(range.from, range.to, code);
}

function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .trim();
}

async function suggestions(editor: Editor, query: string): Promise<Item[]> {
  const host = pageHostOf(editor);
  if (!host) return [{ kind: "empty", message: t("Page links unavailable here") }];
  const hash = query.indexOf("#");
  if (hash < 0) {
    const pages = host.search(query, 12);
    return pages.length > 0
      ? pages.map((page) => ({ kind: "page", page }))
      : [{ kind: "empty", message: t("No page matches “{{query}}”", { query }) }];
  }
  const name = query.slice(0, hash);
  const wanted = fold(query.slice(hash + 1));
  // A database has no headings to aim at (#135).
  const candidates = host.search(name, 12).filter((p) => p.kind !== "database");
  const page =
    candidates.find((p) => fold(p.alias ?? p.title) === fold(name)) ??
    candidates.find((p) => !p.alias) ??
    candidates[0];
  if (!page) return [{ kind: "empty", message: t("No page matches “{{query}}”", { query: name }) }];
  if (!host.headings) return [{ kind: "page", page }];
  let headings: readonly PageHeading[] = [];
  try {
    headings = await host.headings(page.id);
  } catch {
    headings = [];
  }
  const matches = headings.filter((h) => fold(h.text).includes(wanted)).slice(0, 20);
  return matches.length > 0
    ? matches.map((heading) => ({ kind: "heading", page, heading }))
    : [{ kind: "empty", message: t("No heading matches in “{{title}}”", { title: page.title }) }];
}

const PageLink = Node.create({
  name: "pageLink",
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,
  addAttributes() {
    const text = (name: string) => ({
      default: null,
      parseHTML: (element: HTMLElement) => textOf(element.getAttribute(`data-${name}`)),
      renderHTML: (attributes: Record<string, unknown>) =>
        textOf(attributes[name]) ? { [`data-${name}`]: attributes[name] } : {},
    });
    return {
      pageId: text("page-id"),
      anchor: text("anchor"),
      label: text("label"),
      // The alias the link was chosen by (#4): shown while the page keeps it.
      alias: text("alias"),
      title: text("title"),
    };
  },
  parseHTML: () => [{ tag: "a[data-page-id]" }],
  renderHTML: ({ node, HTMLAttributes }) => [
    "a",
    mergeAttributes(
      {
        href: pageHref(String(node.attrs.pageId ?? ""), textOf(node.attrs.anchor)),
        "data-type": "page-link",
      },
      HTMLAttributes,
    ),
    textOf(node.attrs.label) ?? textOf(node.attrs.alias) ?? textOf(node.attrs.title) ?? t("Page"),
  ],
  addNodeView: () => nodeView(PageLinkView, { as: "span" }),
  addCommands() {
    return {
      insertPageLink:
        (range, attrs) =>
        ({ chain }) =>
          chain()
            .insertContentAt(range, [
              {
                type: this.name,
                attrs: {
                  pageId: attrs.pageId,
                  title: attrs.title,
                  anchor: attrs.anchor ?? null,
                  alias: attrs.alias ?? null,
                },
              },
              { type: "text", text: " " },
            ])
            .run(),
    };
  },
  addProseMirrorPlugins() {
    const editor = this.editor;
    return [
      new Plugin({
        key: pageLinkPasteKey,
        props: {
          transformPasted: (slice, view) =>
            inCode(view.state)
              ? slice
              : new Slice(
                  convertPastedLinks(slice.content, editor.schema, pageHostOf(editor)),
                  slice.openStart,
                  slice.openEnd,
                ),
          handlePaste: (view, _event, slice) => linkSelection(view, slice),
          handleDOMEvents: {
            // The Menu key or Shift+F10 on a selected link: the event comes from the editor,
            // which has the focus, not from the link (#783).
            contextmenu: (view, event) => {
              const { selection } = view.state;
              if (event.defaultPrevented || event.button === 2 || event.ctrlKey) return false;
              if (!(selection instanceof NodeSelection)) return false;
              if (selection.node.type.name !== "pageLink") return false;
              const link = view.nodeDOM(selection.from);
              if (!(link instanceof Element)) return false;
              if (!showMenu(editor, selection.node, event, link)) return false;
              event.preventDefault();
              return true;
            },
          },
        },
      }),
      Suggestion<Item, Item>({
        editor: this.editor,
        pluginKey: pageLinkKey,
        ...pageLinkTrigger,
        placement: "bottom-start",
        offset: { mainAxis: 6 },
        allow: ({ state, range }) => pageLinkAllowed(state, range),
        items: ({ query, editor }) => suggestions(editor, query),
        command: ({ editor, range, props }) => {
          if (props.kind === "empty") return;
          // "]]" typed out of habit (Obsidian) are absorbed.
          const after = editor.state.doc.textBetween(
            range.to,
            Math.min(range.to + 2, editor.state.doc.content.size),
          );
          const to = after === "]]" ? range.to + 2 : range.to;
          editor
            .chain()
            .focus()
            .insertPageLink(
              { from: range.from, to },
              {
                pageId: props.page.id,
                title: props.page.title,
                anchor: props.kind === "heading" ? props.heading.anchor : null,
                // Chosen by one of its aliases (#4): the link shows that name while it lasts.
                alias: props.page.alias ?? null,
              },
            )
            .run();
        },
        render: suggestionMenu(PageMenu, pageLinkKey, (props) => props),
      }),
    ];
  },
});

function pageLinkMarkdown(
  attrs: Readonly<Record<string, unknown>> | undefined,
  ctx: MarkdownContext,
): string {
  const pageId = textOf(attrs?.pageId);
  const label = linkText(
    { label: textOf(attrs?.label), alias: textOf(attrs?.alias), title: textOf(attrs?.title) },
    {
      title: pageId ? ctx.pageTitle(pageId) : null,
      aliases: pageId ? ctx.pageAliases(pageId) : null,
    },
  );
  if (!pageId) return ctx.escape(label);
  return `[${ctx.escape(label)}](${pageHref(pageId, textOf(attrs?.anchor))})`;
}

export const pageLink: BlockDefinition = {
  type: "pageLink",
  version: 1,
  extensions: [PageLink],
  toMarkdown: (node, ctx) => pageLinkMarkdown(node.attrs, ctx),
  plainText: (node) =>
    textOf(node.attrs?.label) ?? textOf(node.attrs?.alias) ?? textOf(node.attrs?.title) ?? "",
  slash: [
    {
      id: "page-link",
      command: "page-link",
      title: msg("Link to a page"),
      description: msg("Or type “[[” in the text"),
      keywords: [msg("link"), msg("page"), msg("mention"), "wiki", "[["],
      icon: FileSymlink,
      group: msg("Other blocks"),
      isAvailable: (editor) => pageHostOf(editor) !== null,
      run: (editor, range) => editor.chain().focus().deleteRange(range).insertContent("[[").run(),
    },
  ],
};
