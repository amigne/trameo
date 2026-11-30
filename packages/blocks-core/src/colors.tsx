/**
 * Couleurs nommées (ADR 0009) : le document garde un nom, le thème choisit la teinte.
 * Marques « couleur du texte » et « surlignage », et le panneau qui les applique.
 */
import { type Editor, Mark, markInputRule, markPasteRule, mergeAttributes } from "@tiptap/core";
import type { MarkDefinition, ToolbarPanelProps } from "@trameo/editor";
import { Baseline, Check } from "lucide-react";

export const COLORS = {
  gray: "Gris",
  brown: "Marron",
  orange: "Orange",
  yellow: "Jaune",
  green: "Vert",
  blue: "Bleu",
  purple: "Violet",
  pink: "Rose",
  red: "Rouge",
} as const;

export type ColorName = keyof typeof COLORS;
export const COLOR_NAMES = Object.keys(COLORS) as ColorName[];

/** Nom de couleur conservé tel quel (même inconnu), ou null. */
function colorAttr(value: unknown): string | null {
  return typeof value === "string" && /^[a-z][a-z0-9-]{0,31}$/.test(value) ? value : null;
}

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    trameoColors: {
      setTextColor: (color: string) => ReturnType;
      unsetTextColor: () => ReturnType;
      setHighlight: (color?: string) => ReturnType;
      unsetHighlight: () => ReturnType;
      toggleHighlight: () => ReturnType;
    };
  }
}

export const TextColor = Mark.create({
  name: "textColor",
  addAttributes() {
    return {
      color: {
        default: null,
        parseHTML: (element) => colorAttr(element.getAttribute("data-text-color")),
        renderHTML: (attributes) => ({ "data-text-color": colorAttr(attributes.color) }),
      },
    };
  },
  parseHTML() {
    return [{ tag: "span[data-text-color]" }];
  },
  renderHTML({ HTMLAttributes }) {
    return ["span", mergeAttributes({ class: "trameo-text-color" }, HTMLAttributes), 0];
  },
  addCommands() {
    return {
      setTextColor:
        (color) =>
        ({ commands }) =>
          commands.setMark(this.name, { color }),
      unsetTextColor:
        () =>
        ({ commands }) =>
          commands.unsetMark(this.name),
    };
  },
});

/** `==texte==` (Obsidian, Joplin) surligne en jaune. */
const HIGHLIGHT_INPUT = /(?:^|\s)(==(?!\s+==)((?:[^=]+))==(?!\s+==))$/;
const HIGHLIGHT_PASTE = /(?:^|\s)(==(?!\s+==)((?:[^=]+))==(?!\s+==))/g;

export const Highlight = Mark.create({
  name: "highlight",
  addAttributes() {
    return {
      color: {
        default: "yellow",
        parseHTML: (element) => colorAttr(element.getAttribute("data-color")) ?? "yellow",
        renderHTML: (attributes) => ({ "data-color": colorAttr(attributes.color) ?? "yellow" }),
      },
    };
  },
  parseHTML() {
    return [{ tag: "mark" }];
  },
  renderHTML({ HTMLAttributes }) {
    return ["mark", mergeAttributes({ class: "trameo-highlight" }, HTMLAttributes), 0];
  },
  addCommands() {
    return {
      setHighlight:
        (color = "yellow") =>
        ({ commands }) =>
          commands.setMark(this.name, { color }),
      unsetHighlight:
        () =>
        ({ commands }) =>
          commands.unsetMark(this.name),
      toggleHighlight:
        () =>
        ({ commands }) =>
          commands.toggleMark(this.name, { color: "yellow" }),
    };
  },
  addKeyboardShortcuts() {
    return { "Mod-Shift-h": () => this.editor.commands.toggleHighlight() };
  },
  addInputRules() {
    return [markInputRule({ find: HIGHLIGHT_INPUT, type: this.type })];
  },
  addPasteRules() {
    return [markPasteRule({ find: HIGHLIGHT_PASTE, type: this.type })];
  },
});

function current(editor: Editor, mark: string): string | null {
  return editor.isActive(mark) ? colorAttr(editor.getAttributes(mark).color) : null;
}

function Swatches({
  label,
  kind,
  selected,
  onPick,
}: {
  label: string;
  kind: "text" | "background";
  selected: string | null;
  onPick: (color: string | null) => void;
}) {
  return (
    <fieldset className="trameo-colors-group">
      <legend>{label}</legend>
      <div className="trameo-colors-row">
        {[null, ...COLOR_NAMES].map((color) => {
          const name = color === null ? "Par défaut" : COLORS[color];
          const active = selected === color;
          return (
            <button
              key={color ?? "default"}
              type="button"
              className="trameo-color-swatch"
              data-kind={kind}
              data-color={color ?? "default"}
              aria-label={`${label} : ${name}`}
              aria-pressed={active}
              title={name}
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => onPick(color)}
            >
              {active ? <Check size={12} strokeWidth={2.5} /> : kind === "text" ? "A" : null}
            </button>
          );
        })}
      </div>
    </fieldset>
  );
}

/** Panneau de la barre de mise en forme : couleur du texte et surlignage. */
export function ColorPanel({ editor, close }: ToolbarPanelProps) {
  return (
    <div
      className="trameo-colors"
      role="dialog"
      aria-label="Couleurs"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          editor.commands.focus();
          close();
        }
      }}
    >
      <Swatches
        label="Couleur du texte"
        kind="text"
        selected={current(editor, "textColor")}
        onPick={(color) => {
          const chain = editor.chain().focus();
          (color ? chain.setTextColor(color) : chain.unsetTextColor()).run();
          close();
        }}
      />
      <Swatches
        label="Surlignage"
        kind="background"
        selected={current(editor, "highlight")}
        onPick={(color) => {
          const chain = editor.chain().focus();
          (color ? chain.setHighlight(color) : chain.unsetHighlight()).run();
          close();
        }}
      />
    </div>
  );
}

export const textColorMark: MarkDefinition = {
  type: "textColor",
  extensions: [TextColor],
  // Pas d'équivalent en Markdown : le texte est exporté sans sa couleur.
  toolbar: {
    id: "colors",
    title: "Couleur et surlignage",
    icon: Baseline,
    isActive: (editor) => editor.isActive("textColor") || editor.isActive("highlight"),
    run: () => {},
    panel: ColorPanel,
  },
};

export const highlightMark: MarkDefinition = {
  type: "highlight",
  extensions: [Highlight],
  markdown: { open: () => "<mark>", close: () => "</mark>" },
};
