/**
 * Alignment of paragraphs and headings: left (the default), centered, right, justified.
 * A `textAlign` attribute on the block; missing, the text is aligned left. Markdown has
 * no equivalent: the export keeps the text without its alignment.
 */
import TextAlign from "@tiptap/extension-text-align";
import type { ToolbarItem, ToolbarPanelProps } from "@trameo/editor";
import { AlignCenter, AlignJustify, AlignLeft, AlignRight } from "lucide-react";
import { msg, t } from "./i18n.ts";

export const ALIGNMENTS = ["left", "center", "right", "justify"] as const;
export type Alignment = (typeof ALIGNMENTS)[number];

const CHOICES: ReadonlyArray<{
  value: Alignment;
  label: string;
  shortcut: string;
  icon: typeof AlignLeft;
}> = [
  {
    value: "left",
    get label() {
      return t("Align left");
    },
    shortcut: "Ctrl+Shift+L",
    icon: AlignLeft,
  },
  {
    value: "center",
    get label() {
      return t("Center");
    },
    shortcut: "Ctrl+Shift+E",
    icon: AlignCenter,
  },
  {
    value: "right",
    get label() {
      return t("Align right");
    },
    shortcut: "Ctrl+Shift+R",
    icon: AlignRight,
  },
  {
    value: "justify",
    get label() {
      return t("Justify");
    },
    shortcut: "Ctrl+Shift+J",
    icon: AlignJustify,
  },
];

export const TextAlignment = TextAlign.configure({
  types: ["heading", "paragraph"],
  alignments: [...ALIGNMENTS],
  // No default value: a left-aligned paragraph writes nothing into the page.
  defaultAlignment: null,
});

function current(editor: ToolbarPanelProps["editor"]): Alignment {
  return (
    CHOICES.find((c) => c.value !== "left" && editor.isActive({ textAlign: c.value }))?.value ??
    "left"
  );
}

function AlignPanel({ editor, close }: ToolbarPanelProps) {
  const active = current(editor);
  return (
    <div
      className="trameo-bubble-row"
      role="toolbar"
      aria-label={t("Alignment")}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          editor.commands.focus();
          close();
        }
      }}
    >
      {CHOICES.map(({ value, label, shortcut, icon: Icon }) => (
        <button
          key={value}
          type="button"
          className="trameo-bubble-button"
          aria-label={label}
          aria-pressed={active === value}
          title={`${label} (${shortcut})`}
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => {
            const chain = editor.chain().focus();
            (value === "left" ? chain.unsetTextAlign() : chain.setTextAlign(value)).run();
            close();
          }}
        >
          <Icon size={16} strokeWidth={2} />
        </button>
      ))}
    </div>
  );
}

export const alignToolbar: ToolbarItem = {
  id: "align",
  title: msg("Alignment"),
  icon: AlignLeft,
  isActive: (editor) => current(editor) !== "left",
  run: () => {},
  panel: AlignPanel,
};
