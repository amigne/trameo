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
import { Callout, calloutBlock } from "./callout.tsx";
import { codeBlock } from "./code.tsx";
import { columnBlocks } from "./columns.tsx";
import { databaseView } from "./database.tsx";
import { date } from "./date.tsx";
import { ExitWrapperOnEnter } from "./exit.ts";
import { footnote } from "./footnote.tsx";
import { importedBlock } from "./imported.tsx";
import { mathBlocks } from "./math.tsx";
import { FileDropPaste, mediaBlocks } from "./media.tsx";
import { mention } from "./mention.tsx";
import { pageLink } from "./pagelink.tsx";
import { tableBlocks } from "./table.tsx";
import { tabBlocks } from "./tabs.tsx";
import { taskItem, taskItemMarkdown } from "./tasks.tsx";
import { tableOfContents } from "./toc.tsx";
import { toggleBlocks } from "./toggle.tsx";

const LISTS = "Listes";
const TEXT = "Texte";
const OTHER = "Autres blocs";

function itemBody(item: BlockNode, ctx: MarkdownContext): string {
  return ctx.blocks(item.content, "\n");
}

/** Entier tronqué, ou `fallback` si la valeur n'est pas un nombre (comme `_int` côté serveur). */
function intAttr(node: BlockNode, name: string, fallback: number): number {
  const value = node.attrs?.[name];
  if (typeof value === "boolean" || value === null || value === undefined || value === "")
    return fallback;
  const n = Number(value);
  return Number.isFinite(n) ? Math.trunc(n) : fallback;
}

export const paragraph: BlockDefinition = {
  type: "paragraph",
  // 2 : attribut `textAlign` (alignement), absent par défaut.
  version: 2,
  extensions: [Paragraph],
  toMarkdown: (node, ctx) => escapeLineStart(ctx.inline(node)),
  slash: [
    {
      id: "paragraph",
      command: "text",
      title: "Texte",
      description: "Un simple paragraphe",
      keywords: ["paragraphe", "texte", "text"],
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
  "Grand titre de section",
  "Titre de sous-section",
  "Petit titre",
  "Titre de niveau 4",
  "Titre de niveau 5",
  "Titre de niveau 6",
];

export const heading: BlockDefinition = {
  type: "heading",
  // 2 : niveaux 4 à 6, attribut `textAlign`.
  version: 2,
  extensions: [Heading.configure({ levels: [1, 2, 3, 4, 5, 6] })],
  toMarkdown: (node, ctx) => {
    const level = Math.min(Math.max(intAttr(node, "level", 1), 1), 6);
    return `${"#".repeat(level)} ${ctx.inline(node)}`.trimEnd();
  },
  slash: ([1, 2, 3, 4, 5, 6] as const).map((level) => ({
    id: `heading-${level}`,
    command: `h${level}`,
    title: `Titre ${level}`,
    description: headingHints[level - 1] ?? "",
    keywords: [`h${level}`, "titre", "heading", "#".repeat(level)],
    icon: headingIcons[level],
    group: TEXT,
    run: (editor, range) => editor.chain().focus().deleteRange(range).setHeading({ level }).run(),
  })),
};

export const bulletList: BlockDefinition = {
  type: "bulletList",
  version: 1,
  extensions: [BulletList],
  toMarkdown: (node, ctx) =>
    (node.content ?? []).map((item) => ctx.indent(itemBody(item, ctx), "  ", "- ")).join("\n"),
  slash: [
    {
      id: "bullet-list",
      command: "bullet",
      title: "Liste à puces",
      keywords: ["liste", "puces", "ul", "bullet"],
      icon: List,
      group: LISTS,
      run: (editor, range) => editor.chain().focus().deleteRange(range).toggleBulletList().run(),
    },
  ],
};

export const orderedList: BlockDefinition = {
  type: "orderedList",
  version: 1,
  extensions: [OrderedList],
  toMarkdown: (node, ctx) => {
    const start = intAttr(node, "start", 1);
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
      title: "Liste numérotée",
      keywords: ["liste", "numéros", "ol", "ordered"],
      icon: ListOrdered,
      group: LISTS,
      run: (editor, range) => editor.chain().focus().deleteRange(range).toggleOrderedList().run(),
    },
  ],
};

export const listItem: BlockDefinition = {
  type: "listItem",
  version: 1,
  extensions: [ListItem],
  toMarkdown: (node, ctx) => itemBody(node, ctx),
};

export const taskList: BlockDefinition = {
  type: "taskList",
  version: 1,
  extensions: [TaskList],
  toMarkdown: (node, ctx) =>
    (node.content ?? []).map((item) => taskItemMarkdown(item, ctx)).join("\n"),
  slash: [
    {
      id: "task-list",
      command: "todo",
      title: "Liste de tâches",
      description: "Des cases à cocher",
      keywords: ["tâches", "todo", "cases", "checkbox", "task"],
      icon: ListChecks,
      group: LISTS,
      run: (editor, range) => editor.chain().focus().deleteRange(range).toggleTaskList().run(),
    },
  ],
};

export const blockquote: BlockDefinition = {
  type: "blockquote",
  version: 1,
  extensions: [Blockquote],
  toMarkdown: (node, ctx) => ctx.indent(ctx.blocks(node.content), "> "),
  slash: [
    {
      id: "quote",
      command: "quote",
      title: "Citation",
      keywords: ["citation", "quote", "blockquote"],
      icon: Quote,
      group: TEXT,
      run: (editor, range) => editor.chain().focus().deleteRange(range).toggleBlockquote().run(),
    },
  ],
};

export const horizontalRule: BlockDefinition = {
  type: "horizontalRule",
  version: 1,
  extensions: [HorizontalRule],
  toMarkdown: () => "---",
  plainText: () => "",
  slash: [
    {
      id: "divider",
      command: "divider",
      title: "Séparateur",
      keywords: ["séparateur", "ligne", "hr", "divider"],
      icon: Minus,
      group: OTHER,
      run: (editor, range) => editor.chain().focus().deleteRange(range).setHorizontalRule().run(),
    },
  ],
};

export const hardBreak: BlockDefinition = {
  type: "hardBreak",
  version: 1,
  extensions: [HardBreak],
  toMarkdown: () => "\\\n",
  plainText: () => "\n",
};

export const callout: BlockDefinition = calloutBlock;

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
  databaseView,
  ...mediaBlocks,
  importedBlock,
];

/** Raccourcis de liste (Tab, Maj+Tab, retour arrière), sortie des encadrés et citations,
 * fichiers collés ou déposés, alignement des paragraphes et des titres. */
export const coreExtensions = [ListKeymap, ExitWrapperOnEnter, FileDropPaste, TextAlignment];

export { Callout };
