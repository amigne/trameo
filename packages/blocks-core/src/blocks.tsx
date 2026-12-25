import Blockquote from "@tiptap/extension-blockquote";
import HardBreak from "@tiptap/extension-hard-break";
import Heading from "@tiptap/extension-heading";
import HorizontalRule from "@tiptap/extension-horizontal-rule";
import { BulletList, ListItem, ListKeymap, OrderedList, TaskList } from "@tiptap/extension-list";
import Paragraph from "@tiptap/extension-paragraph";
import {
  type BlockDefinition,
  type BlockNode,
  escapeLineStart,
  type MarkdownContext,
} from "@trameo/editor";
import {
  Heading1,
  Heading2,
  Heading3,
  Heading4,
  Heading5,
  Heading6,
  List,
  ListChecks,
  ListOrdered,
  Minus,
  Pilcrow,
  Quote,
} from "lucide-react";
import { TextAlignment } from "./align.tsx";
import { automationButton } from "./button.tsx";
import { calloutBlock } from "./callout.tsx";
import { codeBlock } from "./code.tsx";
import { columnBlocks } from "./columns.tsx";
import { databaseView } from "./database.tsx";
import { date } from "./date.tsx";
import { ExitWrapperOnEnter } from "./exit.ts";
import { footnote } from "./footnote.tsx";
import { msg, t } from "./i18n.ts";
import { importedBlock } from "./imported.tsx";
import { MarkdownPaste } from "./markdown-paste.ts";
import { mathBlocks } from "./math.tsx";
import { FileDropPaste, mediaBlocks } from "./media.tsx";
import { mention } from "./mention.tsx";
import { pageList } from "./page-list.tsx";
import { pageLink } from "./pagelink.tsx";
import { syncedBlock } from "./synced.tsx";
import { tableBlocks } from "./table.tsx";
import { tabBlocks } from "./tabs.tsx";
import { taskItem, taskItemMarkdown } from "./tasks.tsx";
import { templateContent } from "./template-content.tsx";
import { tableOfContents } from "./toc.tsx";
import { toggleBlocks } from "./toggle.tsx";

const LISTS = msg("Lists");
const TEXT = msg("Text");
const OTHER = msg("Other blocks");

function itemBody(item: BlockNode, ctx: MarkdownContext): string {
  return ctx.blocks(item.content, "\n");
}

/** Truncated integer, or `fallback` if the value is not a number (like `_int` on the server). */
function intAttr(node: BlockNode, name: string, fallback: number): number {
  const value = node.attrs?.[name];
  if (typeof value === "boolean" || value === null || value === undefined || value === "")
    return fallback;
  const n = Number(value);
  return Number.isFinite(n) ? Math.trunc(n) : fallback;
}

const paragraph: BlockDefinition = {
  type: "paragraph",
  // 2: `textAlign` attribute (alignment), missing by default.
  version: 2,
  extensions: [Paragraph],
  toMarkdown: (node, ctx) => escapeLineStart(ctx.inline(node)),
  slash: [
    {
      id: "paragraph",
      command: "text",
      title: msg("Text"),
      description: msg("A plain paragraph"),
      keywords: [msg("paragraph"), msg("text")],
      icon: Pilcrow,
      group: TEXT,
      run: (editor, range) => editor.chain().focus().deleteRange(range).setParagraph().run(),
    },
  ],
};

const headingIcons = {
  1: Heading1,
  2: Heading2,
  3: Heading3,
  4: Heading4,
  5: Heading5,
  6: Heading6,
} as const;
const headingHints = [
  msg("Large section heading"),
  msg("Subsection heading"),
  msg("Small heading"),
  msg("Level 4 heading"),
  msg("Level 5 heading"),
  msg("Level 6 heading"),
];

const heading: BlockDefinition = {
  type: "heading",
  // 2: levels 4 to 6, `textAlign` attribute.
  version: 2,
  extensions: [Heading.configure({ levels: [1, 2, 3, 4, 5, 6] })],
  toMarkdown: (node, ctx) => {
    const level = Math.min(Math.max(intAttr(node, "level", 1), 1), 6);
    return `${"#".repeat(level)} ${ctx.inline(node)}`.trimEnd();
  },
  slash: ([1, 2, 3, 4, 5, 6] as const).map((level) => ({
    id: `heading-${level}`,
    command: `h${level}`,
    get title() {
      return t("Heading {{level}}", { level });
    },
    description: headingHints[level - 1] ?? "",
    keywords: [`h${level}`, msg("heading"), "#".repeat(level)],
    icon: headingIcons[level],
    group: TEXT,
    run: (editor, range) => editor.chain().focus().deleteRange(range).setHeading({ level }).run(),
  })),
};

const bulletList: BlockDefinition = {
  type: "bulletList",
  version: 1,
  extensions: [BulletList],
  toMarkdown: (node, ctx) =>
    (node.content ?? []).map((item) => ctx.indent(itemBody(item, ctx), "  ", "- ")).join("\n"),
  slash: [
    {
      id: "bullet-list",
      command: "bullet",
      title: msg("Bulleted list"),
      keywords: [msg("list"), msg("bullets"), "ul"],
      icon: List,
      group: LISTS,
      run: (editor, range) => editor.chain().focus().deleteRange(range).toggleBulletList().run(),
    },
  ],
};

const orderedList: BlockDefinition = {
  type: "orderedList",
  version: 1,
  extensions: [OrderedList],
  toMarkdown: (node, ctx) => {
    // At most nine digits, like CommonMark.
    const start = Math.min(Math.max(intAttr(node, "start", 1), 0), 999_999_999);
    return (node.content ?? [])
      .map((item, i) => {
        const marker = `${start + i}. `;
        return ctx.indent(itemBody(item, ctx), " ".repeat(marker.length), marker);
      })
      .join("\n");
  },
  slash: [
    {
      id: "ordered-list",
      command: "numbered",
      title: msg("Numbered list"),
      keywords: [msg("list"), msg("numbers"), msg("ordered"), "ol"],
      icon: ListOrdered,
      group: LISTS,
      run: (editor, range) => editor.chain().focus().deleteRange(range).toggleOrderedList().run(),
    },
  ],
};

const listItem: BlockDefinition = {
  type: "listItem",
  version: 1,
  extensions: [ListItem],
  toMarkdown: (node, ctx) => itemBody(node, ctx),
};

const taskList: BlockDefinition = {
  type: "taskList",
  version: 1,
  extensions: [TaskList],
  toMarkdown: (node, ctx) =>
    (node.content ?? []).map((item) => taskItemMarkdown(item, ctx)).join("\n"),
  slash: [
    {
      id: "task-list",
      command: "todo",
      title: msg("Task list"),
      description: msg("Checkboxes"),
      keywords: [msg("tasks"), "todo", msg("checkbox")],
      icon: ListChecks,
      group: LISTS,
      run: (editor, range) => editor.chain().focus().deleteRange(range).toggleTaskList().run(),
    },
  ],
};

const blockquote: BlockDefinition = {
  type: "blockquote",
  version: 1,
  extensions: [Blockquote],
  toMarkdown: (node, ctx) => ctx.indent(ctx.blocks(node.content), "> "),
  slash: [
    {
      id: "quote",
      command: "quote",
      title: msg("Quote"),
      keywords: [msg("quote"), "blockquote"],
      icon: Quote,
      group: TEXT,
      run: (editor, range) => editor.chain().focus().deleteRange(range).toggleBlockquote().run(),
    },
  ],
};

const horizontalRule: BlockDefinition = {
  type: "horizontalRule",
  version: 1,
  extensions: [HorizontalRule],
  toMarkdown: () => "---",
  plainText: () => "",
  slash: [
    {
      id: "divider",
      command: "divider",
      title: msg("Divider"),
      keywords: [msg("divider"), msg("line"), "hr"],
      icon: Minus,
      group: OTHER,
      run: (editor, range) => editor.chain().focus().deleteRange(range).setHorizontalRule().run(),
    },
  ],
};

const hardBreak: BlockDefinition = {
  type: "hardBreak",
  version: 1,
  extensions: [HardBreak],
  toMarkdown: () => "\\\n",
  plainText: () => "\n",
};

const callout: BlockDefinition = calloutBlock;

export const coreBlocks: readonly BlockDefinition[] = [
  paragraph,
  heading,
  bulletList,
  orderedList,
  listItem,
  taskList,
  taskItem,
  blockquote,
  codeBlock,
  horizontalRule,
  hardBreak,
  callout,
  ...toggleBlocks,
  ...tableBlocks,
  ...mathBlocks,
  footnote,
  pageLink,
  mention,
  date,
  ...columnBlocks,
  ...tabBlocks,
  tableOfContents,
  pageList,
  automationButton,
  databaseView,
  syncedBlock,
  templateContent,
  ...mediaBlocks,
  importedBlock,
];

/** List shortcuts (Tab, Shift+Tab, Backspace), leaving callouts and quotes, pasted or
 * dropped files, alignment of paragraphs and headings. */
export const coreExtensions = [
  ListKeymap,
  ExitWrapperOnEnter,
  FileDropPaste,
  MarkdownPaste,
  TextAlignment,
];
