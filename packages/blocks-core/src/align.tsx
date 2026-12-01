/**
 * Alignement des paragraphes et des titres : à gauche (par défaut), centré, à droite,
 * justifié. Un attribut `textAlign` sur le bloc ; absent, le texte est aligné à gauche.
 * Le Markdown n'a pas d'équivalent : l'export garde le texte sans son alignement.
 */
import TextAlign from "@tiptap/extension-text-align";
import type { ToolbarItem, ToolbarPanelProps } from "@trameo/editor";
import { AlignCenter, AlignJustify, AlignLeft, AlignRight } from "lucide-react";

export const ALIGNMENTS = ["left", "center", "right", "justify"] as const;
export type Alignment = (typeof ALIGNMENTS)[number];

const CHOICES: ReadonlyArray<{
  value: Alignment;
  label: string;
  shortcut: string;
  icon: typeof AlignLeft;
}> = [
  { value: "left", label: "Aligner à gauche", shortcut: "Ctrl+Maj+L", icon: AlignLeft },
  { value: "center", label: "Centrer", shortcut: "Ctrl+Maj+E", icon: AlignCenter },
  { value: "right", label: "Aligner à droite", shortcut: "Ctrl+Maj+R", icon: AlignRight },
  { value: "justify", label: "Justifier", shortcut: "Ctrl+Maj+J", icon: AlignJustify },
];

export const TextAlignment = TextAlign.configure({
  types: ["heading", "paragraph"],
  alignments: [...ALIGNMENTS],
  // Aucune valeur par défaut : un paragraphe aligné à gauche n'écrit rien dans la page.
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
      aria-label="Alignement"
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
  title: "Alignement",
  icon: AlignLeft,
  isActive: (editor) => current(editor) !== "left",
  run: () => {},
  panel: AlignPanel,
};
