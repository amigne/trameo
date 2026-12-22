/**
 * Table of contents: the list of the page's headings, kept up to date while typing. A
 * click on an entry goes to the heading. The block stores nothing but its place: the list
 * is computed again when shown as on export.
 */
import { type Editor, mergeAttributes, Node } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { type NodeViewProps, NodeViewWrapper } from "@tiptap/react";
import {
  anchorOf,
  type BlockDefinition,
  type BlockNode,
  headingsOf,
  type MarkdownContext,
  nodeView,
} from "@trameo/editor";
import { ListTree } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { msg, t } from "./i18n.ts";

interface TocEntry {
  readonly text: string;
  readonly level: number;
  readonly anchor: string;
}

function liveEntries(doc: PMNode): TocEntry[] {
  const out: TocEntry[] = [];
  doc.descendants((node) => {
    if (node.type.name !== "heading") return true;
    const text = node.textContent.trim();
    if (text) {
      const level = Number(node.attrs.level ?? 1);
      out.push({ text, level: Number.isFinite(level) ? level : 1, anchor: anchorOf(text) });
    }
    return false;
  });
  return out;
}

function sameEntries(a: readonly TocEntry[], b: readonly TocEntry[]): boolean {
  return (
    a.length === b.length && a.every((e, i) => e.text === b[i]?.text && e.level === b[i]?.level)
  );
}

function useEntries(editor: Editor): TocEntry[] {
  const [entries, setEntries] = useState(() => liveEntries(editor.state.doc));
  useEffect(() => {
    const refresh = () =>
      setEntries((old) => {
        const next = liveEntries(editor.state.doc);
        return sameEntries(old, next) ? old : next;
      });
    refresh();
    editor.on("update", refresh);
    return () => {
      editor.off("update", refresh);
    };
  }, [editor]);
  return entries;
}

/** Headings of the editor's own document, in the order of the entries. */
function headingElements(editor: Editor): HTMLElement[] {
  const root = editor.view.dom;
  return [...root.querySelectorAll<HTMLElement>("h1, h2, h3, h4, h5, h6")].filter(
    (el) => el.closest(".ProseMirror") === root && el.textContent?.trim(),
  );
}

/**
 * Index of the entry being read: the last heading above the upper part of the window
 * (none above it: the first one). -1 without headings.
 */
function useCurrent(editor: Editor, entries: readonly TocEntry[]): number {
  const [current, setCurrent] = useState(-1);
  useEffect(() => {
    if (entries.length === 0) {
      setCurrent(-1);
      return;
    }
    let frame = 0;
    const measure = () => {
      frame = 0;
      const line = window.innerHeight * 0.25;
      const headings = headingElements(editor);
      let found = 0;
      headings.forEach((el, index) => {
        if (el.getBoundingClientRect().top <= line) found = index;
      });
      setCurrent(Math.min(found, entries.length - 1));
    };
    const schedule = () => {
      if (!frame) frame = requestAnimationFrame(measure);
    };
    measure();
    // Any scrolling container of the page: the editor's own, or the window.
    document.addEventListener("scroll", schedule, { capture: true, passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      document.removeEventListener("scroll", schedule, { capture: true });
      window.removeEventListener("resize", schedule);
      if (frame) cancelAnimationFrame(frame);
    };
  }, [editor, entries]);
  return current;
}

function TocView({ editor, selected }: NodeViewProps) {
  const entries = useEntries(editor);
  const current = useCurrent(editor, entries);
  // Expanding is a choice of this display only: never written in the document.
  const [expanded, setExpanded] = useState(false);
  const [overflows, setOverflows] = useState(false);
  const scroller = useRef<HTMLElement>(null);
  const listId = useId();
  const top = Math.min(...entries.map((e) => e.level));
  const listed = entries.length > 0;

  // Whether the list is taller than the box, measured with the limited height.
  useEffect(() => {
    const box = scroller.current;
    if (!box || expanded || !listed) return;
    const check = () => setOverflows(box.scrollHeight > box.clientHeight + 1);
    check();
    const observer = new ResizeObserver(check);
    observer.observe(box);
    const list = box.firstElementChild;
    if (list) observer.observe(list);
    return () => observer.disconnect();
  }, [expanded, listed]);

  // The entry being read stays in view inside the box, without scrolling the page.
  useEffect(() => {
    const box = scroller.current;
    if (!box || expanded || current < 0) return;
    const item = box.querySelectorAll<HTMLElement>("li")[current];
    if (!item) return;
    const margin = item.offsetHeight;
    if (item.offsetTop - margin < box.scrollTop) {
      box.scrollTop = Math.max(0, item.offsetTop - margin);
    } else if (item.offsetTop + item.offsetHeight + margin > box.scrollTop + box.clientHeight) {
      box.scrollTop = item.offsetTop + item.offsetHeight + margin - box.clientHeight;
    }
  }, [current, expanded]);

  return (
    <NodeViewWrapper
      as="nav"
      className="trameo-toc"
      aria-label={t("Table of contents")}
      data-selected={selected || undefined}
      data-expanded={expanded || undefined}
      contentEditable={false}
    >
      <div className="trameo-toc-head">
        <span className="trameo-toc-title">{t("Contents")}</span>
        {(overflows || expanded) && (
          <button
            type="button"
            className="trameo-toc-toggle"
            aria-expanded={expanded}
            aria-controls={listId}
            onClick={() => setExpanded(!expanded)}
          >
            {expanded ? t("Show less") : t("Show all")}
          </button>
        )}
      </div>
      {entries.length === 0 ? (
        <p className="trameo-toc-empty">
          {t("The table of contents will list the headings of the page once it has some.")}
        </p>
      ) : (
        <section
          ref={scroller}
          id={listId}
          className="trameo-toc-scroll"
          // Scrollable with the keyboard when it overflows.
          tabIndex={overflows && !expanded ? 0 : undefined}
          aria-label={t("Headings")}
        >
          <ol className="trameo-toc-list">
            {entries.map((entry, index) => (
              <li
                // biome-ignore lint/suspicious/noArrayIndexKey: two headings may have the same text.
                key={`${entry.anchor}-${index}`}
                style={{ paddingInlineStart: `${(entry.level - top) * 1.25}em` }}
                data-level={entry.level}
                data-depth={entry.level - top}
              >
                {/* The editor's link handling scrolls to the heading on a plain click. */}
                <a
                  className="trameo-toc-link"
                  href={`#${entry.anchor}`}
                  aria-current={index === current ? "location" : undefined}
                >
                  {entry.text}
                </a>
              </li>
            ))}
          </ol>
        </section>
      )}
    </NodeViewWrapper>
  );
}

const TableOfContents = Node.create({
  name: "tableOfContents",
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  parseHTML: () => [{ tag: 'nav[data-type="table-of-contents"]' }],
  renderHTML: ({ HTMLAttributes }) => [
    "nav",
    mergeAttributes(HTMLAttributes, { "data-type": "table-of-contents", class: "trameo-toc" }),
  ],
  addNodeView: () => nodeView(TocView),
});

/**
 * Table of contents in Markdown: a bulleted list of links to the anchors, indented by
 * level from the highest heading. A document without headings gives nothing.
 */
function tocMarkdown(doc: BlockNode, ctx: MarkdownContext): string {
  const entries = headingsOf(doc);
  if (entries.length === 0) return "";
  const top = Math.min(...entries.map((e) => e.level));
  return entries
    .map((e) => `${"  ".repeat(e.level - top)}- [${ctx.escape(e.text)}](#${e.anchor})`)
    .join("\n");
}

export const tableOfContents: BlockDefinition = {
  type: "tableOfContents",
  version: 1,
  extensions: [TableOfContents],
  // The conversion only has the node: the whole document is passed to it through `ctx.root`.
  toMarkdown: (_node, ctx) => (ctx.root ? tocMarkdown(ctx.root, ctx) : ""),
  plainText: () => "",
  slash: [
    {
      id: "table-of-contents",
      command: "toc",
      title: msg("Table of contents"),
      description: msg("The list of the headings of the page"),
      keywords: [msg("table of contents"), "toc", msg("headings"), msg("outline"), msg("index")],
      icon: ListTree,
      group: msg("Other blocks"),
      // An empty paragraph after the table of contents, to go on writing below.
      run: (editor, range) =>
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent([{ type: "tableOfContents" }, { type: "paragraph" }])
          .run(),
    },
  ],
};
