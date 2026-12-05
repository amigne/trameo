import Bold from "@tiptap/extension-bold";
import Code from "@tiptap/extension-code";
import Italic from "@tiptap/extension-italic";
import Link from "@tiptap/extension-link";
import Strike from "@tiptap/extension-strike";
import Subscript from "@tiptap/extension-subscript";
import Superscript from "@tiptap/extension-superscript";
import Underline from "@tiptap/extension-underline";
import type { MarkDefinition } from "@trameo/editor";
import {
  Bold as BoldIcon,
  Code as CodeIcon,
  Italic as ItalicIcon,
  Strikethrough,
  Subscript as SubscriptIcon,
  Superscript as SuperscriptIcon,
  Underline as UnderlineIcon,
} from "lucide-react";
import { highlightMark, textColorMark } from "./colors.tsx";
import { msg } from "./i18n.ts";

function delimiter(token: string): NonNullable<MarkDefinition["markdown"]> {
  return { open: () => token, close: () => token };
}

function tag(name: string): NonNullable<MarkDefinition["markdown"]> {
  return { open: () => `<${name}>`, close: () => `</${name}>` };
}

/**
 * Order matters: it is the order in which marks open in Markdown (the link outside, the
 * code inside) and the order of the bar's buttons. The server follows the same order.
 */
export const coreMarks: readonly MarkDefinition[] = [
  {
    type: "link",
    extensions: [
      Link.configure({
        openOnClick: false,
        autolink: true,
        linkOnPaste: true,
        defaultProtocol: "https",
        HTMLAttributes: { rel: "noopener noreferrer nofollow", target: "_blank" },
      }),
    ],
    markdown: {
      open: () => "[",
      close: (attrs) => `](${String(attrs.href ?? "")})`,
    },
  },
  {
    type: "bold",
    extensions: [Bold],
    markdown: delimiter("**"),
    toolbar: {
      id: "bold",
      title: msg("Bold"),
      icon: BoldIcon,
      shortcut: "Mod+B",
      isActive: (editor) => editor.isActive("bold"),
      run: (editor) => editor.chain().focus().toggleBold().run(),
    },
  },
  {
    type: "italic",
    extensions: [Italic],
    markdown: delimiter("*"),
    toolbar: {
      id: "italic",
      title: msg("Italic"),
      icon: ItalicIcon,
      shortcut: "Mod+I",
      isActive: (editor) => editor.isActive("italic"),
      run: (editor) => editor.chain().focus().toggleItalic().run(),
    },
  },
  {
    type: "underline",
    extensions: [Underline],
    markdown: { open: () => "<u>", close: () => "</u>" },
    toolbar: {
      id: "underline",
      title: msg("Underline"),
      icon: UnderlineIcon,
      shortcut: "Mod+U",
      isActive: (editor) => editor.isActive("underline"),
      run: (editor) => editor.chain().focus().toggleUnderline().run(),
    },
  },
  {
    type: "strike",
    extensions: [Strike],
    markdown: delimiter("~~"),
    toolbar: {
      id: "strike",
      title: msg("Strikethrough"),
      icon: Strikethrough,
      shortcut: "Mod+Shift+S",
      isActive: (editor) => editor.isActive("strike"),
      run: (editor) => editor.chain().focus().toggleStrike().run(),
    },
  },
  highlightMark,
  {
    type: "superscript",
    extensions: [Superscript],
    markdown: tag("sup"),
    toolbar: {
      id: "superscript",
      title: msg("Superscript"),
      icon: SuperscriptIcon,
      shortcut: "Mod+.",
      isActive: (editor) => editor.isActive("superscript"),
      run: (editor) => editor.chain().focus().toggleSuperscript().run(),
    },
  },
  {
    type: "subscript",
    extensions: [Subscript],
    markdown: tag("sub"),
    toolbar: {
      id: "subscript",
      title: msg("Subscript"),
      icon: SubscriptIcon,
      shortcut: "Mod+,",
      isActive: (editor) => editor.isActive("subscript"),
      run: (editor) => editor.chain().focus().toggleSubscript().run(),
    },
  },
  {
    type: "code",
    extensions: [Code],
    markdown: { open: () => "`", close: () => "`", raw: true },
    toolbar: {
      id: "code",
      title: msg("Code"),
      icon: CodeIcon,
      shortcut: "Mod+E",
      isActive: (editor) => editor.isActive("code"),
      run: (editor) => editor.chain().focus().toggleCode().run(),
    },
  },
  textColorMark,
];
