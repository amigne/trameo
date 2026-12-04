/**
 * Liens vers une page (ADR 0009) : `[[` cherche une page de l'espace, `[[Page#titre` vise
 * un de ses titres. Le lien affiche le titre actuel de la page et l'ouvre au clic.
 */
import { type Editor, mergeAttributes, Node, type Range } from "@tiptap/core";
import { PluginKey } from "@tiptap/pm/state";
import {
  type NodeViewProps,
  NodeViewWrapper,
  ReactNodeViewRenderer,
  ReactRenderer,
} from "@tiptap/react";
import Suggestion, {
  exitSuggestion,
  type SuggestionKeyDownProps,
  type SuggestionProps,
} from "@tiptap/suggestion";
import {
  type BlockDefinition,
  IconGlyph,
  linkText,
  type MarkdownContext,
  type PageHeading,
  type PageRef,
  pageHostOf,
  usePage,
} from "@trameo/editor";
import { FileSymlink, FileText, Hash } from "lucide-react";
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";

function textOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/** Caractères qui couperaient un lien Markdown, encodés comme dans une adresse. */
function hrefPart(text: string): string {
  return text.replace(/[\s()<>]/g, (c) =>
    c === " " ? "%20" : `%${c.charCodeAt(0).toString(16).toUpperCase().padStart(2, "0")}`,
  );
}

export function pageHref(pageId: string, anchor: string | null): string {
  return `/p/${hrefPart(pageId)}${anchor ? `#${hrefPart(anchor)}` : ""}`;
}

/** Ancre lisible : « installer-trameo » devient « installer trameo ». */
function anchorLabel(anchor: string): string {
  return anchor.replace(/-/g, " ");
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

  const open = () => {
    if (pageId && host && !missing) host.open(pageId, anchor);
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
            ? "Cette page n'existe plus, ou vous n'y avez pas accès"
            : page?.trashed
              ? "Page à la corbeille"
              : realTitle && title !== realTitle
                ? `Page « ${realTitle} »`
                : undefined
        }
        onClick={(event) => {
          if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
          event.preventDefault();
          open();
        }}
      >
        <span className="trameo-page-link-icon" aria-hidden>
          {page?.icon ? (
            <IconGlyph icon={page.icon} size={14} />
          ) : (
            <FileText size={14} strokeWidth={2} />
          )}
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
      /** Remplace `range` par un lien vers la page (et l'ancre) choisie. */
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

interface MenuHandle {
  onKeyDown(event: KeyboardEvent): boolean;
}

type MenuProps = SuggestionProps<Item, Item>;

const PageMenu = forwardRef<MenuHandle, MenuProps>(function PageMenu(
  { items, command, query },
  ref,
) {
  const [active, setActive] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const choices = items.filter((item) => item.kind !== "empty");

  // biome-ignore lint/correctness/useExhaustiveDependencies: on revient en tête à chaque recherche.
  useEffect(() => setActive(0), [query]);
  useEffect(() => {
    list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  useImperativeHandle(ref, () => ({
    onKeyDown(event) {
      if (choices.length === 0) return false;
      if (event.key === "ArrowDown") {
        setActive((i) => (i + 1) % choices.length);
        return true;
      }
      if (event.key === "ArrowUp") {
        setActive((i) => (i - 1 + choices.length) % choices.length);
        return true;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        const item = choices[active];
        if (item) command(item);
        return true;
      }
      return false;
    },
  }));

  const empty = items.find((item) => item.kind === "empty");
  if (choices.length === 0) {
    return (
      <div className="trameo-slash trameo-slash-empty">
        {empty?.kind === "empty" ? empty.message : "Aucune page"}
      </div>
    );
  }
  return (
    <div ref={list} className="trameo-slash" role="listbox" aria-label="Lier une page">
      <div className="trameo-slash-group">
        {choices[0]?.kind === "heading" ? "Titres de la page" : "Pages"}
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
              ) : item.kind === "page" && item.page.icon ? (
                <IconGlyph icon={item.page.icon} size={16} strokeWidth={1.75} />
              ) : (
                <FileText size={16} strokeWidth={1.75} />
              )}
            </span>
            <span className="trameo-slash-text">
              {item.kind === "heading" ? (
                <>
                  <span className="trameo-slash-title">{item.heading.text}</span>
                  <span className="trameo-slash-description">
                    Titre {item.heading.level} · {item.page.alias ?? item.page.title}
                  </span>
                </>
              ) : item.kind === "page" && item.page.alias ? (
                <>
                  <span className="trameo-slash-title">{item.page.alias}</span>
                  <span className="trameo-slash-description">Alias de « {item.page.title} »</span>
                </>
              ) : item.kind === "page" ? (
                <>
                  <span className="trameo-slash-title">{item.page.title}</span>
                  <span className="trameo-slash-description">Tapez « # » pour viser un titre</span>
                </>
              ) : null}
            </span>
          </div>
        );
      })}
    </div>
  );
});

export const pageLinkKey = new PluginKey("trameoPageLink");

function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase()
    .trim();
}

async function suggestions(editor: Editor, query: string): Promise<Item[]> {
  const host = pageHostOf(editor);
  if (!host) return [{ kind: "empty", message: "Liens de page indisponibles ici" }];
  const hash = query.indexOf("#");
  if (hash < 0) {
    const pages = host.search(query, 12);
    return pages.length > 0
      ? pages.map((page) => ({ kind: "page", page }))
      : [{ kind: "empty", message: `Aucune page ne correspond à « ${query} »` }];
  }
  const name = query.slice(0, hash);
  const wanted = fold(query.slice(hash + 1));
  const candidates = host.search(name, 12);
  const page =
    candidates.find((p) => fold(p.alias ?? p.title) === fold(name)) ??
    candidates.find((p) => !p.alias) ??
    candidates[0];
  if (!page) return [{ kind: "empty", message: `Aucune page ne correspond à « ${name} »` }];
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
    : [{ kind: "empty", message: `Aucun titre ne correspond dans « ${page.title} »` }];
}

export const PageLink = Node.create({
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
    textOf(node.attrs.label) ?? textOf(node.attrs.alias) ?? textOf(node.attrs.title) ?? "Page",
  ],
  addNodeView: () => ReactNodeViewRenderer(PageLinkView, { as: "span" }),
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
    return [
      Suggestion<Item, Item>({
        editor: this.editor,
        pluginKey: pageLinkKey,
        char: "[[",
        allowSpaces: true,
        placement: "bottom-start",
        offset: { mainAxis: 6 },
        allow: ({ state, range }) => {
          const parent = state.doc.resolve(range.from).parent;
          return parent.type.spec.code !== true;
        },
        items: ({ query, editor }) => suggestions(editor, query),
        command: ({ editor, range, props }) => {
          if (props.kind === "empty") return;
          // Les « ]] » tapés par habitude (Obsidian) sont absorbés.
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
        render: () => {
          let renderer: ReactRenderer<MenuHandle, MenuProps> | null = null;
          let unmount: (() => void) | null = null;
          return {
            onStart: (props) => {
              renderer = new ReactRenderer(PageMenu, { props, editor: props.editor });
              unmount = props.mount(renderer.element as HTMLElement);
            },
            onUpdate: (props) => renderer?.updateProps(props),
            onKeyDown: ({ event, view }: SuggestionKeyDownProps) => {
              if (event.key === "Escape") {
                exitSuggestion(view, pageLinkKey);
                return true;
              }
              return renderer?.ref?.onKeyDown(event) ?? false;
            },
            onExit: () => {
              unmount?.();
              renderer?.destroy();
              renderer = null;
              unmount = null;
            },
          };
        },
      }),
    ];
  },
});

export function pageLinkMarkdown(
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
      title: "Lien vers une page",
      description: "Ou tapez « [[ » dans le texte",
      keywords: ["lien", "page", "mention", "wiki", "[[", "link"],
      icon: FileSymlink,
      group: "Autres blocs",
      isAvailable: (editor) => pageHostOf(editor) !== null,
      run: (editor, range) => editor.chain().focus().deleteRange(range).insertContent("[[").run(),
    },
  ],
};
