/**
 * Example module: a "progress bar" block, and the reference external module (#226).
 *
 * It only imports `@trameo/module-api` (TipTap included: Trameo provides it) and React,
 * and declares the module API range it was written for (`api`).
 *
 * It shows everything a third-party module can bring, with the same tools as the core
 * blocks: a TipTap node, a React view, an entry of the "/" menu, conversion to Markdown
 * and plain text. Its server counterpart is in `python/`.
 *
 * The block's type starts with the module's name (`progress…`) so as not to collide with
 * another module's blocks.
 */
import {
  type BlockNode,
  defineModule,
  type MarkdownContext,
  mergeAttributes,
  msg,
  Node,
  type NodeViewProps,
  NodeViewWrapper,
  ReactNodeViewRenderer,
  useT,
} from "@trameo/module-api";
import { Gauge } from "lucide-react";
import { useId } from "react";
import en from "../locales/en.json" with { type: "json" };
import fr from "../locales/fr.json" with { type: "json" };

/** Messages of the module, in its own namespace (its id), ADR 0027. */
const useProgressT = () => useT("progress");

export const PROGRESS_TYPE = "progressBar";
const SEGMENTS = 10;

/** Value brought back to an integer between 0 and 100 (same rule on the server). */
export function clampValue(value: unknown): number {
  const n = Math.trunc(Number(value));
  return Number.isFinite(n) ? Math.min(Math.max(n, 0), 100) : 0;
}

function labelOf(node: BlockNode): string {
  const label = node.attrs?.label;
  return typeof label === "string" ? label : "";
}

/** "▰▰▰▰▱▱▱▱▱▱ 40 % — Label": readable as is in a Markdown file. */
function toMarkdown(node: BlockNode, ctx: MarkdownContext): string {
  const value = clampValue(node.attrs?.value);
  const filled = Math.floor((value + 5) / 10);
  const bar = "▰".repeat(filled) + "▱".repeat(SEGMENTS - filled);
  const label = labelOf(node);
  return label ? `${bar} ${value} % — ${ctx.escape(label)}` : `${bar} ${value} %`;
}

function plainText(node: BlockNode): string {
  const value = clampValue(node.attrs?.value);
  const label = labelOf(node);
  return label ? `${label} ${value} %` : `${value} %`;
}

function ProgressView({ node, updateAttributes, editor, selected }: NodeViewProps) {
  const value = clampValue(node.attrs.value);
  const label = typeof node.attrs.label === "string" ? node.attrs.label : "";
  const id = useId();
  const t = useProgressT();
  const editable = editor.isEditable;
  return (
    <NodeViewWrapper className="trameo-progress" data-selected={selected || undefined}>
      <div className="trameo-progress-head">
        <input
          className="trameo-progress-label"
          value={label}
          placeholder={t("Label")}
          aria-label={t("Progress label")}
          readOnly={!editable}
          onChange={(event) => updateAttributes({ label: event.target.value })}
        />
        <label className="trameo-progress-value" htmlFor={id}>
          {value} %
        </label>
      </div>
      <div className="trameo-progress-track" aria-hidden="true">
        <div className="trameo-progress-fill" style={{ width: `${value}%` }} />
      </div>
      {editable && (
        <input
          id={id}
          className="trameo-progress-range"
          type="range"
          min={0}
          max={100}
          step={5}
          value={value}
          aria-label={t("Progress")}
          onChange={(event) => updateAttributes({ value: clampValue(event.target.value) })}
        />
      )}
    </NodeViewWrapper>
  );
}

export const ProgressBar = Node.create({
  name: PROGRESS_TYPE,
  group: "block",
  atom: true,
  draggable: true,
  selectable: true,
  addAttributes() {
    return {
      value: {
        default: 0,
        parseHTML: (element) => clampValue(element.getAttribute("data-value")),
        renderHTML: (attributes) => ({ "data-value": clampValue(attributes.value) }),
      },
      label: {
        default: "",
        parseHTML: (element) => element.getAttribute("data-label") ?? "",
        renderHTML: (attributes) => ({ "data-label": attributes.label ?? "" }),
      },
    };
  },
  parseHTML() {
    return [{ tag: 'div[data-type="progress-bar"]' }];
  },
  renderHTML({ HTMLAttributes }) {
    return ["div", mergeAttributes({ "data-type": "progress-bar" }, HTMLAttributes)];
  },
  addNodeView() {
    return ReactNodeViewRenderer(ProgressView);
  },
});

export const progressModule = defineModule({
  id: "progress",
  name: "Progress bar (example)",
  api: "^1.0",
  messages: { en, fr },
  blocks: [
    {
      type: PROGRESS_TYPE,
      // 2 (#227): the value is stored as an integer between 0 and 100.
      version: 2,
      migrations: { 1: (node) => ({ ...node.attrs, value: clampValue(node.attrs?.value) }) },
      extensions: [ProgressBar],
      toMarkdown,
      plainText,
      slash: [
        {
          id: "progress-bar",
          command: "progress",
          title: msg("Progress bar"),
          description: msg("Track progress (example module)"),
          keywords: [msg("progress"), msg("percentage")],
          icon: Gauge,
          group: msg("Modules"),
          run: (editor, range) =>
            editor
              .chain()
              .focus()
              .deleteRange(range)
              .insertContent({ type: PROGRESS_TYPE, attrs: { value: 0, label: "" } })
              .run(),
        },
      ],
    },
  ],
});

export default progressModule;
