import { mergeAttributes, Node } from "@tiptap/core";
import {
  NodeViewContent,
  type NodeViewProps,
  NodeViewWrapper,
  ReactNodeViewRenderer,
} from "@tiptap/react";
import { type BlockDefinition, IconGlyph, useEditable } from "@trameo/editor";
import {
  Bug,
  ChevronRight,
  CircleCheck,
  CircleHelp,
  Flame,
  Info,
  Lightbulb,
  ListTree,
  MessageSquareWarning,
  OctagonAlert,
  Quote,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";

/**
 * Tons d'un encadré, et leur mot-clé dans les alertes de GitHub et les encadrés d'Obsidian
 * (`> [!NOTE]`). Les cinq premiers mots-clés sont ceux de GitHub.
 */
export const CALLOUT_TONES = {
  info: { label: "Information", alert: "NOTE", icon: Info },
  tip: { label: "Astuce", alert: "TIP", icon: Lightbulb },
  important: { label: "Important", alert: "IMPORTANT", icon: Flame },
  warning: { label: "Attention", alert: "WARNING", icon: TriangleAlert },
  danger: { label: "Danger", alert: "CAUTION", icon: OctagonAlert },
  success: { label: "Réussite", alert: "SUCCESS", icon: CircleCheck },
  question: { label: "Question", alert: "QUESTION", icon: CircleHelp },
  bug: { label: "Bogue", alert: "BUG", icon: Bug },
  example: { label: "Exemple", alert: "EXAMPLE", icon: ListTree },
  quote: { label: "Citation", alert: "QUOTE", icon: Quote },
} as const;

export type CalloutTone = keyof typeof CALLOUT_TONES;
const TONES = Object.keys(CALLOUT_TONES) as CalloutTone[];

/** État de départ d'un encadré repliable ; null s'il ne se replie pas. */
export type CalloutFold = "open" | "closed" | null;

function toneOf(value: unknown): CalloutTone {
  return typeof value === "string" && value in CALLOUT_TONES ? (value as CalloutTone) : "info";
}

function foldOf(value: unknown): CalloutFold {
  return value === "open" || value === "closed" ? value : null;
}

function textOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/** Premier caractère visible (un émoji composé compte pour un). */
function firstGrapheme(text: string): string {
  const trimmed = text.trim();
  if (!trimmed) return "";
  const segmenter = new Intl.Segmenter("fr", { granularity: "grapheme" });
  return segmenter.segment(trimmed)[Symbol.iterator]().next().value?.segment ?? "";
}

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    callout: {
      /** Entoure les blocs sélectionnés d'un encadré. */
      setCallout: (attrs?: { tone?: CalloutTone }) => ReturnType;
    };
  }
}

function CalloutMenu({
  node,
  updateAttributes,
  onClose,
}: Pick<NodeViewProps, "node" | "updateAttributes"> & { onClose: () => void }) {
  const tone = toneOf(node.attrs.tone);
  const icon = textOf(node.attrs.icon);
  const title = textOf(node.attrs.title);
  const fold = foldOf(node.attrs.fold);
  const root = useRef<HTMLDivElement>(null);
  const [emoji, setEmoji] = useState(icon ?? "");

  useEffect(() => {
    const onDown = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as globalThis.Node)) onClose();
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [onClose]);

  return (
    <div
      ref={root}
      className="trameo-callout-menu"
      role="dialog"
      aria-label="Réglages de l'encadré"
      contentEditable={false}
      onKeyDown={(event) => {
        if (event.key === "Escape") onClose();
      }}
    >
      <div className="trameo-callout-tones">
        {TONES.map((t) => {
          const Icon = CALLOUT_TONES[t].icon;
          return (
            <button
              key={t}
              type="button"
              aria-pressed={t === tone}
              data-tone={t}
              className="trameo-callout-tone"
              onClick={() => updateAttributes({ tone: t })}
            >
              <Icon size={14} strokeWidth={2} />
              {CALLOUT_TONES[t].label}
            </button>
          );
        })}
      </div>
      <label className="trameo-callout-field">
        Émoji
        <input
          value={emoji}
          placeholder="Icône du ton"
          maxLength={16}
          onChange={(event) => {
            setEmoji(event.target.value);
            updateAttributes({ icon: firstGrapheme(event.target.value) || null });
          }}
        />
      </label>
      <label className="trameo-callout-check">
        <input
          type="checkbox"
          checked={title !== null}
          onChange={(event) =>
            updateAttributes({
              title: event.target.checked ? CALLOUT_TONES[tone].label : null,
            })
          }
        />
        Titre
      </label>
      <label className="trameo-callout-check">
        <input
          type="checkbox"
          checked={fold !== null}
          onChange={(event) => updateAttributes({ fold: event.target.checked ? "open" : null })}
        />
        Repliable
      </label>
      {fold !== null && (
        <label className="trameo-callout-check">
          <input
            type="checkbox"
            checked={fold === "closed"}
            onChange={(event) =>
              updateAttributes({ fold: event.target.checked ? "closed" : "open" })
            }
          />
          Replié à l'ouverture de la page
        </label>
      )}
    </div>
  );
}

function CalloutView({ node, updateAttributes, editor }: NodeViewProps) {
  const tone = toneOf(node.attrs.tone);
  const { icon: Icon, label } = CALLOUT_TONES[tone];
  const emoji = textOf(node.attrs.icon);
  const title = textOf(node.attrs.title);
  const fold = foldOf(node.attrs.fold);
  // Replier un encadré est local à cet affichage : rien n'est écrit dans la page.
  const [collapsed, setCollapsed] = useState(fold === "closed");
  const [menu, setMenu] = useState(false);
  const editable = useEditable(editor);
  const showTitle = title !== null || fold !== null;
  const isCollapsed = fold !== null && collapsed;

  return (
    <NodeViewWrapper
      className="trameo-callout"
      data-tone={tone}
      data-collapsed={isCollapsed || undefined}
    >
      <div className="trameo-callout-aside" contentEditable={false}>
        <button
          type="button"
          className="trameo-callout-icon"
          aria-label={editable ? `${label} : réglages de l'encadré` : label}
          aria-haspopup={editable ? "dialog" : undefined}
          aria-expanded={editable ? menu : undefined}
          title={editable ? `${label} (cliquer pour changer)` : label}
          disabled={!editable}
          onClick={() => setMenu((open) => !open)}
        >
          {emoji ? (
            <IconGlyph icon={emoji} size={18} className="trameo-callout-emoji" />
          ) : (
            <Icon size={18} strokeWidth={1.75} />
          )}
        </button>
        {menu && (
          <CalloutMenu
            node={node}
            updateAttributes={updateAttributes}
            onClose={() => setMenu(false)}
          />
        )}
      </div>
      <div className="trameo-callout-main">
        {showTitle && (
          <div className="trameo-callout-title" contentEditable={false}>
            {editable ? (
              <input
                value={title ?? ""}
                placeholder={label}
                aria-label="Titre de l'encadré"
                onChange={(event) =>
                  updateAttributes({ title: event.target.value === "" ? null : event.target.value })
                }
              />
            ) : (
              <span>{title ?? label}</span>
            )}
            {fold !== null && (
              <button
                type="button"
                className="trameo-callout-fold"
                aria-expanded={!isCollapsed}
                aria-label={isCollapsed ? "Déplier l'encadré" : "Replier l'encadré"}
                onClick={() => setCollapsed((c) => !c)}
              >
                <ChevronRight size={16} strokeWidth={2} />
              </button>
            )}
          </div>
        )}
        <NodeViewContent className="trameo-callout-body" />
      </div>
    </NodeViewWrapper>
  );
}

export const Callout = Node.create({
  name: "callout",
  group: "block",
  content: "block+",
  defining: true,
  addAttributes() {
    return {
      tone: {
        default: "info",
        parseHTML: (element) => toneOf(element.getAttribute("data-tone")),
        renderHTML: (attributes) => ({ "data-tone": toneOf(attributes.tone) }),
      },
      icon: {
        default: null,
        parseHTML: (element) => textOf(element.getAttribute("data-icon")),
        renderHTML: (attributes) =>
          textOf(attributes.icon) ? { "data-icon": attributes.icon } : {},
      },
      title: {
        default: null,
        parseHTML: (element) => textOf(element.getAttribute("data-title")),
        renderHTML: (attributes) =>
          textOf(attributes.title) ? { "data-title": attributes.title } : {},
      },
      fold: {
        default: null,
        parseHTML: (element) => foldOf(element.getAttribute("data-fold")),
        renderHTML: (attributes) =>
          foldOf(attributes.fold) ? { "data-fold": attributes.fold } : {},
      },
    };
  },
  parseHTML() {
    return [{ tag: 'div[data-type="callout"]' }];
  },
  renderHTML({ HTMLAttributes }) {
    return ["div", mergeAttributes({ "data-type": "callout" }, HTMLAttributes), 0];
  },
  addNodeView() {
    return ReactNodeViewRenderer(CalloutView);
  },
  addCommands() {
    return {
      setCallout:
        (attrs = {}) =>
        ({ commands }) =>
          commands.wrapIn(this.name, { tone: attrs.tone ?? "info" }),
    };
  },
});

export const calloutBlock: BlockDefinition = {
  type: "callout",
  version: 2,
  extensions: [Callout],
  toMarkdown: (node, ctx) => {
    const alert = CALLOUT_TONES[toneOf(node.attrs?.tone)].alert;
    const fold = foldOf(node.attrs?.fold);
    const title = textOf(node.attrs?.title);
    const head = `> [!${alert}]${fold === "closed" ? "-" : fold === "open" ? "+" : ""}${
      title ? ` ${ctx.escape(title.replace(/\n/g, " "))}` : ""
    }`;
    const body = ctx.blocks(node.content);
    return body === "" ? head : `${head}\n${ctx.indent(body, "> ")}`;
  },
  plainText: (node, ctx) => {
    const title = textOf(node.attrs?.title);
    const body = (node.content ?? []).map((child) => ctx.text(child)).join("\n");
    return title ? `${title}\n${body}` : body;
  },
  slash: [
    {
      id: "callout",
      command: "callout",
      title: "Encadré",
      description: "Mettre une information en valeur",
      keywords: ["encadré", "callout", "note", "alerte", "info", "admonition"],
      icon: MessageSquareWarning,
      group: "Autres blocs",
      run: (editor, range) => editor.chain().focus().deleteRange(range).setCallout().run(),
    },
  ],
};
