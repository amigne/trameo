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

function delimiter(token: string): NonNullable<MarkDefinition["markdown"]> {
  return { open: () => token, close: () => token };
}

function tag(name: string): NonNullable<MarkDefinition["markdown"]> {
  return { open: () => `<${name}>`, close: () => `</${name}>` };
}

/**
 * L'ordre compte : c'est celui dans lequel les marques s'ouvrent en Markdown (le lien à
 * l'extérieur, le code à l'intérieur) et celui des boutons de la barre. Le serveur suit le
 * même ordre.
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
      title: "Gras",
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
      title: "Italique",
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
      title: "Souligné",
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
      title: "Barré",
      icon: Strikethrough,
      shortcut: "Mod+Maj+S",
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
      title: "Exposant",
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
      title: "Indice",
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
      title: "Code",
      icon: CodeIcon,
      shortcut: "Mod+E",
      isActive: (editor) => editor.isActive("code"),
      run: (editor) => editor.chain().focus().toggleCode().run(),
    },
  },
  textColorMark,
];
