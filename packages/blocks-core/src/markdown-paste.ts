/**
 * Pasting Markdown text (#356): plain text that reads as Markdown becomes the editor's
 * blocks and marks (headings, lists, tasks, quotes, callouts, code, tables, rules, bold,
 * italic, strikethrough, inline code, links). Runs in the page, offline too.
 *
 * Follows the import's converter (`server/src/trameo/transfer/markdown_in.py`) for the
 * blocks they share, without what needs the server (pages, files, embedded HTML).
 * Formatted content (HTML), files and pastes inside code keep the usual paste;
 * Ctrl+Shift+V pastes the text as is.
 */
import { Extension } from "@tiptap/core";
import { closeHistory } from "@tiptap/pm/history";
import { Fragment, type Node as PMNode, type Schema, Slice } from "@tiptap/pm/model";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { yUndoPluginKey } from "@tiptap/y-tiptap";
import { hasLinkScheme, insertable } from "@trameo/editor";
import MarkdownIt, { type Token } from "markdown-it";

type Json = {
  type: string;
  attrs?: Record<string, unknown>;
  content?: Json[];
  text?: string;
  marks?: Json[];
};

const parser = new MarkdownIt("commonmark", { html: false, linkify: false }).enable([
  "table",
  "strikethrough",
]);

/** Above this size, the text is pasted as is. */
const MAX_TEXT = 200_000;

const CALLOUT = /^\[!([A-Za-z][\w-]*)\]([+-]?)[ \t]*(.*)$/;
const CALLOUT_TONES: Record<string, string> = {
  note: "info",
  info: "info",
  todo: "info",
  abstract: "info",
  summary: "info",
  tldr: "info",
  tip: "tip",
  hint: "tip",
  important: "important",
  success: "success",
  check: "success",
  done: "success",
  question: "question",
  help: "question",
  faq: "question",
  warning: "warning",
  attention: "warning",
  caution: "danger",
  danger: "danger",
  error: "danger",
  failure: "danger",
  fail: "danger",
  missing: "danger",
  bug: "bug",
  example: "example",
  quote: "quote",
  cite: "quote",
};
const TASK = /^\[([ xX])\][ \t]+/;
const safeHref = (href: string) => href.startsWith("#") || hasLinkScheme(href);

// Every repeated part is bounded, so a long line that never matches costs a bounded
// amount of work per character instead of a scan to the end of the line (#407).
const INLINE_SYNTAX = [
  /(\*\*|__)\S(?:[^\n]{0,100}?\S)?\1/, // bold
  /(^|[^\w*])\*\S(?:[^*\n]{0,100}?\S)?\*(?!\*)/, // italic
  /~~\S(?:[^\n]{0,100}?\S)?~~/, // strikethrough
  /`[^`\n]{1,200}`/, // code
  /\[[^[\]\n]{1,200}\]\([^()\s]{1,500}\)/, // link
];

/**
 * Does the text read as Markdown? Block syntax (heading, list, quote, fence, table, rule)
 * or inline syntax (bold, italic, strikethrough, code, link). Plain text keeps the
 * usual paste.
 */
export function looksLikeMarkdown(text: string): boolean {
  if (/^ {0,3}(#{1,6}[ \t]|>|[-*+][ \t]|\d{1,9}[.)][ \t]|```|~~~)/m.test(text)) return true;
  if (/^ {0,3}([-*_])([ \t]*\1){2,}[ \t]*$/m.test(text)) return true;
  if (/^ {0,3}\|?[ \t]*:?-{3,}:?[ \t]*(\|[ \t]*:?-{3,}:?[ \t]*)+\|?[ \t]*$/m.test(text))
    return true;
  return INLINE_SYNTAX.some((pattern) => pattern.test(text));
}

/** The token at `i`: the converter only reads indexes within the list. */
function at(tokens: readonly Token[], i: number): Token {
  const token = tokens[i];
  if (!token) throw new RangeError(`no token at ${i}`);
  return token;
}

function paragraph(content: Json[] = []): Json {
  return content.length ? { type: "paragraph", content } : { type: "paragraph" };
}

function close(tokens: Token[], start: number, end: number): number {
  const level = at(tokens, start).level;
  const closing = at(tokens, start).type.replace(/_open$/, "_close");
  for (let j = start + 1; j < end; j++) {
    if (at(tokens, j).type === closing && at(tokens, j).level === level) return j;
  }
  return end - 1;
}

function inline(children: readonly Token[]): Json[] {
  const out: Json[] = [];
  let marks: Json[] = [];
  const text = (value: string, extra: Json[] = []) => {
    if (!value) return;
    const all = [...marks, ...extra];
    out.push(
      all.length ? { type: "text", text: value, marks: all } : { type: "text", text: value },
    );
  };
  const pop = (name: string) => {
    const i = marks.map((m) => m.type).lastIndexOf(name);
    if (i >= 0) marks = [...marks.slice(0, i), ...marks.slice(i + 1)];
  };
  const NAMES: Record<string, string> = { em: "italic", strong: "bold", s: "strike" };
  const links: boolean[] = [];
  for (const token of children) {
    const kind = token.type;
    if (kind === "text") text(token.content);
    else if (kind === "softbreak") text(" ");
    else if (kind === "hardbreak") out.push({ type: "hardBreak" });
    else if (kind === "code_inline") text(token.content, [{ type: "code" }]);
    else if (kind.endsWith("_open") && NAMES[kind.slice(0, -5)]) {
      marks = [...marks, { type: NAMES[kind.slice(0, -5)] ?? "" }];
    } else if (kind.endsWith("_close") && NAMES[kind.slice(0, -6)]) {
      pop(NAMES[kind.slice(0, -6)] ?? "");
    } else if (kind === "link_open") {
      const href = String(token.attrGet("href") ?? "");
      const safe = safeHref(href);
      links.push(safe);
      if (safe) marks = [...marks, { type: "link", attrs: { href } }];
    } else if (kind === "link_close") {
      if (links.pop()) pop("link");
    } else if (kind === "image") {
      // An online image is not fetched: its address stays, as a link.
      const src = String(token.attrGet("src") ?? "");
      const alt = token.children?.map((c: Token) => c.content).join("") || src;
      text(alt, safeHref(src) ? [{ type: "link", attrs: { href: src } }] : []);
    } else text(token.content);
  }
  return trim(out);
}

function trim(nodes: Json[]): Json[] {
  const out = nodes.map((n) => ({ ...n }));
  const blank = (n: Json | undefined) =>
    !!n && (n.type === "hardBreak" || (n.type === "text" && !n.text?.trim()));
  while (blank(out[0])) out.shift();
  while (blank(out[out.length - 1])) out.pop();
  const first = out[0];
  if (first?.type === "text") first.text = (first.text ?? "").trimStart();
  const last = out[out.length - 1];
  if (last?.type === "text") last.text = (last.text ?? "").trimEnd();
  return out.filter((n) => n.type !== "text" || n.text);
}

function itemBody(blocks: Json[]): Json[] {
  return blocks[0]?.type === "paragraph" ? blocks : [paragraph(), ...blocks];
}

function blocks(tokens: Token[], start: number, end: number): Json[] {
  const out: Json[] = [];
  let i = start;
  while (i < end) {
    const token = at(tokens, i);
    const kind = token.type;
    if (kind.endsWith("_open")) {
      const last = close(tokens, i, end);
      out.push(...container(tokens, i, last));
      i = last + 1;
      continue;
    }
    if (kind === "fence" || kind === "code_block") {
      const language = kind === "fence" ? token.info.trim().split(/\s+/)[0] || null : null;
      const code = token.content.endsWith("\n") ? token.content.slice(0, -1) : token.content;
      const node: Json = { type: "codeBlock", attrs: { language } };
      if (code) node.content = [{ type: "text", text: code }];
      out.push(node);
    } else if (kind === "hr") out.push({ type: "horizontalRule" });
    else if (kind === "inline") {
      const content = inline(token.children ?? []);
      if (content.length) out.push(paragraph(content));
    }
    i += 1;
  }
  return out;
}

function container(tokens: Token[], start: number, last: number): Json[] {
  const token = at(tokens, start);
  const kind = token.type.replace(/_open$/, "");
  if (kind === "heading") {
    const level = Math.min(Math.max(Number(token.tag.slice(1)), 1), 6);
    const content = inline(tokens[start + 1]?.children ?? []);
    const node: Json = { type: "heading", attrs: { level } };
    if (content.length) node.content = content;
    return [node];
  }
  if (kind === "blockquote") return [quote(tokens, start + 1, last)];
  if (kind === "bullet_list" || kind === "ordered_list") return [list(tokens, start, last)];
  if (kind === "table") return [table(tokens, start + 1, last)];
  return blocks(tokens, start + 1, last);
}

function quote(tokens: Token[], start: number, end: number): Json {
  const first = tokens.slice(start, end).find((t) => t.type === "inline");
  const head = first?.children?.[0];
  const match = head?.type === "text" ? CALLOUT.exec(head.content) : null;
  if (!first?.children || !match) {
    const content = blocks(tokens, start, end);
    return { type: "blockquote", content: content.length ? content : [paragraph()] };
  }
  // `> [!type]+- Title`: the callout's header (Obsidian, GitHub).
  const [, name = "", foldMark = "", heading = ""] = match;
  const kind = name.toLowerCase();
  let rest = first.children.slice(1);
  let extra = "";
  for (let next = rest[0]; next && next.type !== "softbreak" && next.type !== "hardbreak"; ) {
    extra += next.content;
    rest = rest.slice(1);
    next = rest[0];
  }
  first.children = rest.slice(1);
  let title = (heading + extra).trim();
  // The kind is pasted text: only the table's own keys (#541).
  const known = Object.hasOwn(CALLOUT_TONES, kind);
  if (!known && !title) title = kind.charAt(0).toUpperCase() + kind.slice(1);
  const attrs: Record<string, unknown> = { tone: known ? CALLOUT_TONES[kind] : "info" };
  if (title) attrs.title = title;
  const fold = foldMark === "-" ? "closed" : foldMark === "+" ? "open" : null;
  if (fold) attrs.fold = fold;
  const content = blocks(tokens, start, end);
  return { type: "callout", attrs, content: content.length ? content : [paragraph()] };
}

function list(tokens: Token[], start: number, last: number): Json {
  const ordered = at(tokens, start).type === "ordered_list_open";
  const items: [number, number][] = [];
  for (let i = start + 1; i < last; i++) {
    if (at(tokens, i).type === "list_item_open") {
      const end = close(tokens, i, last);
      items.push([i + 1, end]);
      i = end;
    }
  }
  const firstText = (s: number, e: number): Token | null => {
    for (let i = s; i < e; i++) {
      if (at(tokens, i).type === "inline") {
        const child = at(tokens, i).children?.[0];
        return child?.type === "text" ? child : null;
      }
      if (at(tokens, i).type !== "paragraph_open") return null;
    }
    return null;
  };
  const marker = (s: number, e: number) => {
    const text = firstText(s, e)?.content ?? "";
    const match = TASK.exec(text) ?? /^\[([ xX])\]$/.exec(text);
    return match ? (match[1] ?? null) : null;
  };
  const head = items[0];
  if (!ordered && head && marker(...head) !== null) {
    return {
      type: "taskList",
      content: items.map(([s, e]) => {
        const m = marker(s, e);
        const head = firstText(s, e);
        if (m !== null && head)
          head.content = head.content.replace(TASK, "").replace(/^\[[ xX]\]$/, "");
        return {
          type: "taskItem",
          attrs: { checked: m === "x" || m === "X" },
          content: itemBody(blocks(tokens, s, e)),
        };
      }),
    };
  }
  const content = items.map(([s, e]) => ({
    type: "listItem",
    content: itemBody(blocks(tokens, s, e)),
  }));
  if (!ordered) return { type: "bulletList", content };
  const first = Number(at(tokens, start).attrGet("start") ?? 1);
  return { type: "orderedList", attrs: { start: Number.isFinite(first) ? first : 1 }, content };
}

function table(tokens: Token[], start: number, end: number): Json {
  const rows: Json[] = [];
  for (let i = start; i < end; i++) {
    if (at(tokens, i).type !== "tr_open") continue;
    const last = close(tokens, i, end);
    const cells: Json[] = [];
    for (let j = i + 1; j < last; j++) {
      const cell = at(tokens, j);
      if (cell.type !== "th_open" && cell.type !== "td_open") continue;
      const next = tokens[j + 1];
      const content = next?.type === "inline" ? inline(next.children ?? []) : [];
      cells.push({
        type: cell.type === "th_open" ? "tableHeader" : "tableCell",
        attrs: { colspan: 1, rowspan: 1 },
        content: [paragraph(content)],
      });
    }
    if (cells.length) rows.push({ type: "tableRow", content: cells });
    i = last;
  }
  return { type: "table", content: rows };
}

/** The blocks of a Markdown text, as ProseMirror JSON. */
export function markdownToBlocks(text: string): Json[] {
  const tokens = parser.parse(text, {});
  return blocks(tokens, 0, tokens.length);
}

/** A slice of whole blocks, whose first and last text blocks join the text around. */
function joined(nodes: readonly PMNode[]): Slice {
  const first = nodes[0];
  const last = nodes[nodes.length - 1];
  return new Slice(
    Fragment.fromArray([...nodes]),
    first?.isTextblock ? 1 : 0,
    last?.isTextblock ? 1 : 0,
  );
}

/** The slice to paste, or null when the schema cannot hold the converted blocks. */
function markdownSlice(schema: Schema, text: string): Slice | null {
  const content = insertable(markdownToBlocks(text));
  if (content.length === 0) return null;
  try {
    const nodes = content.map((json) => schema.nodeFromJSON(json));
    for (const node of nodes) node.check();
    return joined(nodes);
  } catch {
    return null;
  }
}

/** The text as is, a paragraph per line, as the usual paste of plain text gives it. */
function plainSlice(schema: Schema, text: string): Slice {
  const lines = text.split("\n");
  return joined(
    lines.map((line) => schema.node("paragraph", null, line ? schema.text(line) : undefined)),
  );
}

/** VS Code and the editors built on it copy code as HTML too: read their text. */
function fromCodeEditor(data: DataTransfer): boolean {
  return data.types.includes("vscode-editor-data");
}

const key = new PluginKey("trameoMarkdownPaste");

export const MarkdownPaste = Extension.create({
  name: "trameoMarkdownPaste",
  addProseMirrorPlugins() {
    // Ctrl+Shift+V pastes the text as is.
    let shift = false;
    return [
      new Plugin({
        key,
        props: {
          handleDOMEvents: {
            keydown: (_view, event) => {
              shift = event.shiftKey;
              return false;
            },
            keyup: (_view, event) => {
              shift = event.shiftKey;
              return false;
            },
          },
          handlePaste: (view, event) => {
            const data = event.clipboardData;
            if (!data || shift || data.files.length > 0) return false;
            if (data.types.includes("text/html") && !fromCodeEditor(data)) return false;
            const raw = data.getData("text/plain").replace(/\r\n?/g, "\n");
            if (!raw || raw.length > MAX_TEXT || !looksLikeMarkdown(raw)) return false;
            const { $from } = view.state.selection;
            if ($from.parent.type.spec.code) return false;
            const slice = markdownSlice(view.state.schema, raw);
            if (!slice) return false;
            // First the text as is, then its conversion: undo gives back the text.
            const from = view.state.selection.from;
            const asText = view.state.tr.replaceSelection(plainSlice(view.state.schema, raw));
            const to = asText.selection.from;
            view.dispatch(asText);
            // Yjs's undo history merges close edits: the conversion is a step of its own.
            yUndoPluginKey.getState(view.state)?.undoManager.stopCapturing();
            const converted = closeHistory(view.state.tr.replaceRange(from, to, slice));
            view.dispatch(converted.scrollIntoView());
            return true;
          },
        },
      }),
    ];
  },
});
