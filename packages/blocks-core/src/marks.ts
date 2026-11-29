import Bold from "@tiptap/extension-bold";
import Code from "@tiptap/extension-code";
import Italic from "@tiptap/extension-italic";
import Link from "@tiptap/extension-link";
import Strike from "@tiptap/extension-strike";
import Underline from "@tiptap/extension-underline";
import type { MarkDefinition } from "@trameo/editor";
import {
  Bold as BoldIcon,
  Code as CodeIcon,
  Italic as ItalicIcon,
  Strikethrough,
  Underline as UnderlineIcon,
} from "lucide-react";

function delimiter(token: string): NonNullable<MarkDefinition["markdown"]> {
  return { open: () => token, close: () => token };
}

/**
 * L'ordre compte : c'est celui dans lequel les marques s'ouvrent en Markdown (le lien à
 * l'extérieur, le code à l'intérieur). Le serveur suit le même ordre.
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
];
