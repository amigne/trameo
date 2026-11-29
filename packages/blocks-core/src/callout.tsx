import { mergeAttributes, Node } from "@tiptap/core";
import {
  NodeViewContent,
  type NodeViewProps,
  NodeViewWrapper,
  ReactNodeViewRenderer,
} from "@tiptap/react";
import type { BlockDefinition } from "@trameo/editor";
import { Info, Lightbulb, MessageSquareWarning, OctagonAlert, TriangleAlert } from "lucide-react";

/** Tons d'un encadré, et leur équivalent dans les alertes de GitHub (`> [!NOTE]`). */
export const CALLOUT_TONES = {
  info: { label: "Information", alert: "NOTE", icon: Info },
  tip: { label: "Astuce", alert: "TIP", icon: Lightbulb },
  warning: { label: "Attention", alert: "WARNING", icon: TriangleAlert },
  danger: { label: "Danger", alert: "CAUTION", icon: OctagonAlert },
} as const;

export type CalloutTone = keyof typeof CALLOUT_TONES;
const TONES = Object.keys(CALLOUT_TONES) as CalloutTone[];

function toneOf(value: unknown): CalloutTone {
  return typeof value === "string" && value in CALLOUT_TONES ? (value as CalloutTone) : "info";
}

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    callout: {
      /** Entoure les blocs sélectionnés d'un encadré. */
      setCallout: (attrs?: { tone?: CalloutTone }) => ReturnType;
    };
  }
}

function CalloutView({ node, updateAttributes, editor }: NodeViewProps) {
  const tone = toneOf(node.attrs.tone);
  const { icon: Icon, label } = CALLOUT_TONES[tone];
  const next = TONES[(TONES.indexOf(tone) + 1) % TONES.length] as CalloutTone;
  return (
    <NodeViewWrapper className="trameo-callout" data-tone={tone}>
      <button
        type="button"
        contentEditable={false}
        className="trameo-callout-icon"
        aria-label={`${label} : changer en « ${CALLOUT_TONES[next].label} »`}
        title={`${label} (cliquer pour changer)`}
        disabled={!editor.isEditable}
        onClick={() => updateAttributes({ tone: next })}
      >
        <Icon size={18} strokeWidth={1.75} />
      </button>
      <NodeViewContent className="trameo-callout-body" />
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
  version: 1,
  extensions: [Callout],
  toMarkdown: (node, ctx) => {
    const alert = CALLOUT_TONES[toneOf(node.attrs?.tone)].alert;
    const body = ctx.blocks(node.content);
    return body === "" ? `> [!${alert}]` : `> [!${alert}]\n${ctx.indent(body, "> ")}`;
  },
  slash: [
    {
      id: "callout",
      title: "Encadré",
      description: "Mettre une information en valeur",
      keywords: ["encadré", "callout", "note", "alerte", "info"],
      icon: MessageSquareWarning,
      group: "Autres blocs",
      run: (editor, range) => editor.chain().focus().deleteRange(range).setCallout().run(),
    },
  ],
};
