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
import { msg, t } from "./i18n.ts";

/**
 * Tones of a callout, and their keyword in GitHub alerts and Obsidian callouts
 * (`> [!NOTE]`). The first five keywords are GitHub's.
 */
export const CALLOUT_TONES = {
  info: {
    get label() {
      return t("Information");
    },
    alert: "NOTE",
    icon: Info,
  },
  tip: {
    get label() {
      return t("Tip");
    },
    alert: "TIP",
    icon: Lightbulb,
  },
  important: {
    get label() {
      return t("Important");
    },
    alert: "IMPORTANT",
    icon: Flame,
  },
  warning: {
    get label() {
      return t("Warning");
    },
    alert: "WARNING",
    icon: TriangleAlert,
  },
  danger: {
    get label() {
      return t("Danger");
    },
    alert: "CAUTION",
    icon: OctagonAlert,
  },
  success: {
    get label() {
      return t("Success");
    },
    alert: "SUCCESS",
    icon: CircleCheck,
  },
  question: {
    get label() {
      return t("Question");
    },
    alert: "QUESTION",
    icon: CircleHelp,
  },
  bug: {
    get label() {
      return t("Bug");
    },
    alert: "BUG",
    icon: Bug,
  },
  example: {
    get label() {
      return t("Example");
    },
    alert: "EXAMPLE",
    icon: ListTree,
  },
  quote: {
    get label() {
      return t("Quote");
    },
    alert: "QUOTE",
    icon: Quote,
  },
} as const;

export type CalloutTone = keyof typeof CALLOUT_TONES;
const TONES = Object.keys(CALLOUT_TONES) as CalloutTone[];

/** Initial state of a collapsible callout; null if it does not collapse. */
export type CalloutFold = "open" | "closed" | null;

function toneOf(value: unknown): CalloutTone {
  return typeof value === "string" && Object.hasOwn(CALLOUT_TONES, value)
    ? (value as CalloutTone)
    : "info";
}

function foldOf(value: unknown): CalloutFold {
  return value === "open" || value === "closed" ? value : null;
}

function textOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/** First visible character (a composed emoji counts as one). */
function firstGrapheme(text: string): string {
  const trimmed = text.trim();
  if (!trimmed) return "";
  const segmenter = new Intl.Segmenter(undefined, { granularity: "grapheme" });
  return segmenter.segment(trimmed)[Symbol.iterator]().next().value?.segment ?? "";
}

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    callout: {
      /** Wraps the selected blocks in a callout. */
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
      aria-label={t("Callout settings")}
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
        {t("Emoji")}
        <input
          value={emoji}
          placeholder={t("Icon of the tone")}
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
        {t("Title")}
      </label>
      <label className="trameo-callout-check">
        <input
          type="checkbox"
          checked={fold !== null}
          onChange={(event) => updateAttributes({ fold: event.target.checked ? "open" : null })}
        />
        {t("Collapsible")}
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
          {t("Collapsed when the page opens")}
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
  // Collapsing a callout is local to this view: nothing is written into the page.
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
          aria-label={editable ? t("{{label}}: callout settings", { label }) : label}
          aria-haspopup={editable ? "dialog" : undefined}
          aria-expanded={editable ? menu : undefined}
          title={editable ? t("{{label}} (click to change)", { label }) : label}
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
                aria-label={t("Callout title")}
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
                aria-label={isCollapsed ? t("Expand the callout") : t("Collapse the callout")}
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
      title: msg("Callout"),
      description: msg("Highlight a piece of information"),
      keywords: [msg("callout"), msg("note"), msg("alert"), "info", "admonition"],
      icon: MessageSquareWarning,
      group: msg("Other blocks"),
      run: (editor, range) => editor.chain().focus().deleteRange(range).setCallout().run(),
    },
  ],
};
