import Blockquote from "@tiptap/extension-blockquote";
import CodeBlock from "@tiptap/extension-code-block";
import HardBreak from "@tiptap/extension-hard-break";
import Heading from "@tiptap/extension-heading";
import HorizontalRule from "@tiptap/extension-horizontal-rule";
import {
  BulletList,
  ListItem,
  ListKeymap,
  OrderedList,
  TaskItem,
  TaskList,
} from "@tiptap/extension-list";
import Paragraph from "@tiptap/extension-paragraph";
import {
  type BlockDefinition,
  type BlockNode,
  escapeLineStart,
  type MarkdownContext,
} from "@trameo/editor";
import {
  Code2,
  Heading1,
  Heading2,
  Heading3,
  List,
  ListChecks,
  ListOrdered,
  Minus,
  Pilcrow,
  Quote,
} from "lucide-react";
import { Callout, calloutBlock } from "./callout.tsx";
import { ExitWrapperOnEnter } from "./exit.ts";
import { FileDropPaste, mediaBlocks } from "./media.tsx";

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

function attr<T>(node: BlockNode, name: string, fallback: T): T {
  const value = node.attrs?.[name];
  return value === undefined || value === null ? fallback : (value as T);
}

export const paragraph: BlockDefinition = {
  type: "paragraph",
  version: 1,
  extensions: [Paragraph],
  toMarkdown: (node, ctx) => escapeLineStart(ctx.inline(node)),
  slash: [
    {
      id: "paragraph",
      title: "Texte",
      description: "Un simple paragraphe",
      keywords: ["paragraphe", "texte", "text"],
      icon: Pilcrow,
      group: TEXT,
      run: (editor, range) => editor.chain().focus().deleteRange(range).setParagraph().run(),
    },
  ],
};

const headingIcons = { 1: Heading1, 2: Heading2, 3: Heading3 } as const;

export const heading: BlockDefinition = {
  type: "heading",
  version: 1,
  extensions: [Heading.configure({ levels: [1, 2, 3] })],
  toMarkdown: (node, ctx) => {
    const level = Math.min(Math.max(intAttr(node, "level", 1), 1), 6);
    return `${"#".repeat(level)} ${ctx.inline(node)}`.trimEnd();
  },
  slash: ([1, 2, 3] as const).map((level) => ({
    id: `heading-${level}`,
    title: `Titre ${level}`,
    description:
      ["Grand titre de section", "Titre de sous-section", "Petit titre"][level - 1] ?? "",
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
    (node.content ?? [])
      .map((item) => {
        const box = attr<unknown>(item, "checked", false) === true ? "[x]" : "[ ]";
        return ctx.indent(itemBody(item, ctx), "  ", `- ${box} `);
      })
      .join("\n"),
  slash: [
    {
      id: "task-list",
      title: "Liste de tâches",
      description: "Des cases à cocher",
      keywords: ["tâches", "todo", "cases", "checkbox", "task"],
      icon: ListChecks,
      group: LISTS,
      run: (editor, range) => editor.chain().focus().deleteRange(range).toggleTaskList().run(),
    },
  ],
};

export const taskItem: BlockDefinition = {
  type: "taskItem",
  version: 1,
  extensions: [TaskItem.configure({ nested: true })],
  toMarkdown: (node, ctx) => itemBody(node, ctx),
};

export const blockquote: BlockDefinition = {
  type: "blockquote",
  version: 1,
  extensions: [Blockquote],
  toMarkdown: (node, ctx) => ctx.indent(ctx.blocks(node.content), "> "),
  slash: [
    {
      id: "quote",
      title: "Citation",
      keywords: ["citation", "quote", "blockquote"],
      icon: Quote,
      group: TEXT,
      run: (editor, range) => editor.chain().focus().deleteRange(range).toggleBlockquote().run(),
    },
  ],
};

export const codeBlock: BlockDefinition = {
  type: "codeBlock",
  version: 1,
  extensions: [CodeBlock],
  toMarkdown: (node, ctx) => {
    const code = ctx.text(node);
    let fence = "```";
    while (code.includes(fence)) fence += "`";
    const language = attr(node, "language", "");
    return `${fence}${language}\n${code}\n${fence}`;
  },
  slash: [
    {
      id: "code",
      title: "Code",
      description: "Bloc de code",
      keywords: ["code", "programme", "pre"],
      icon: Code2,
      group: OTHER,
      run: (editor, range) => editor.chain().focus().deleteRange(range).setCodeBlock().run(),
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
  ...mediaBlocks,
];

/** Raccourcis de liste (Tab, Maj+Tab, retour arrière), sortie des encadrés et citations,
 * fichiers collés ou déposés. */
export const coreExtensions = [ListKeymap, ExitWrapperOnEnter, FileDropPaste];

export { Callout };
