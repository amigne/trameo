/**
 * Math formulas (ADR 0009), as blocks and in the text, written in LaTeX. KaTeX (≈ 250 KB
 * and its fonts) is only downloaded with the first formula shown.
 */
import { InputRule, mergeAttributes, Node, nodeInputRule } from "@tiptap/core";
import { type NodeViewProps, NodeViewWrapper } from "@tiptap/react";
import type { BlockDefinition } from "@trameo/editor";
import { nodeView, useEditable } from "@trameo/editor";
import { Radical, Sigma } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { msg, t } from "./i18n.ts";

type Katex = typeof import("katex").default;

let katexPromise: Promise<Katex> | null = null;
let katexLoaded: Katex | null = null;

function loadKatex(): Promise<Katex> {
  katexPromise ??= Promise.all([import("katex"), import("katex/dist/katex.min.css")]).then(
    ([module]) => {
      katexLoaded = module.default;
      return module.default;
    },
  );
  return katexPromise;
}

/** KaTeX, once loaded; the component redraws when it arrives. */
function useKatex(): Katex | null {
  const [katex, setKatex] = useState<Katex | null>(katexLoaded);
  useEffect(() => {
    if (katex) return;
    let active = true;
    loadKatex()
      .then((k) => active && setKatex(() => k))
      .catch((error) => console.warn("KaTeX indisponible", error));
    return () => {
      active = false;
    };
  }, [katex]);
  return katex;
}

/** A longer formula is shown as its source: drawing it would freeze the page. */
export const MAX_LATEX = 5000;

/** The HTML of a formula; null when it is too long or nested too deep to be drawn. */
export function formulaHtml(katex: Katex, latex: string, display: boolean): string | null {
  if (latex.length > MAX_LATEX) return null;
  try {
    return katex.renderToString(latex, {
      displayMode: display,
      throwOnError: false,
      strict: "ignore",
      trust: false,
      output: "htmlAndMathml",
      // In em: a formula does not cover the page.
      maxSize: 100,
      maxExpand: 500,
    });
  } catch {
    return null;
  }
}

function latexOf(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function Rendered({ latex, display }: { latex: string; display: boolean }) {
  const katex = useKatex();
  if (latex.trim() === "") {
    return <span className="trameo-math-empty">{display ? t("Empty formula") : t("formula")}</span>;
  }
  const html = katex ? formulaHtml(katex, latex, display) : null;
  if (html === null) return <code className="trameo-math-source">{latex}</code>;
  // KaTeX produces its own HTML, without scripts or links (`trust: false`).
  // biome-ignore lint/security/noDangerouslySetInnerHtml: KaTeX rendering, see above.
  return <span className="trameo-math-render" dangerouslySetInnerHTML={{ __html: html }} />;
}

function MathEditor({
  initial,
  display,
  onSave,
  onClose,
}: {
  initial: string;
  display: boolean;
  onSave: (latex: string) => void;
  onClose: () => void;
}) {
  const [value, setValue] = useState(initial);
  const area = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    area.current?.focus();
    area.current?.select();
  }, []);
  return (
    <span className="trameo-math-editor" data-display={display || undefined}>
      <textarea
        ref={area}
        value={value}
        rows={display ? 3 : 1}
        spellCheck={false}
        placeholder={display ? "\\int_0^1 x^2 \\, dx" : "E = mc^2"}
        aria-label={t("LaTeX formula")}
        onChange={(event) => setValue(event.target.value)}
        onBlur={() => onSave(value)}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            onClose();
          } else if (event.key === "Enter" && (!display || event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            onSave(value);
          }
        }}
      />
      <span className="trameo-math-preview" aria-hidden>
        <Rendered latex={value} display={display} />
      </span>
      <span className="trameo-math-hint">
        {display ? t("Ctrl+Enter to confirm, Escape to cancel") : t("Enter to confirm")}
      </span>
    </span>
  );
}

function MathView({ node, updateAttributes, editor, selected, getPos }: NodeViewProps) {
  const display = node.type.name === "mathBlock";
  const latex = latexOf(node.attrs.latex);
  const editable = useEditable(editor);
  // A formula just inserted opens in edit mode.
  const [editing, setEditing] = useState(editable && latex === "");

  const close = () => {
    setEditing(false);
    const pos = getPos();
    if (typeof pos === "number") {
      editor
        .chain()
        .focus()
        .setTextSelection(pos + node.nodeSize)
        .run();
    }
  };

  return (
    <NodeViewWrapper
      as={display ? "div" : "span"}
      className={display ? "trameo-math trameo-math-block" : "trameo-math trameo-math-inline"}
      data-selected={selected || undefined}
    >
      {editing ? (
        <MathEditor
          initial={latex}
          display={display}
          onSave={(next) => {
            if (next !== latex) updateAttributes({ latex: next });
            close();
          }}
          onClose={close}
        />
      ) : (
        <button
          type="button"
          disabled={!editable}
          className="trameo-math-view"
          title={editable ? t("Edit the formula") : latex}
          onClick={() => setEditing(true)}
        >
          <Rendered latex={latex} display={display} />
        </button>
      )}
    </NodeViewWrapper>
  );
}

const latexAttribute = {
  latex: {
    default: "",
    parseHTML: (element: HTMLElement) => element.getAttribute("data-latex") ?? "",
    renderHTML: (attributes: Record<string, unknown>) => ({
      "data-latex": latexOf(attributes.latex),
    }),
  },
};

const MathInline = Node.create({
  name: "mathInline",
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,
  addAttributes: () => latexAttribute,
  parseHTML: () => [{ tag: 'span[data-type="math-inline"]' }],
  renderHTML: ({ HTMLAttributes }) => [
    "span",
    mergeAttributes({ "data-type": "math-inline" }, HTMLAttributes),
  ],
  addNodeView: () => nodeView(MathView, { as: "span" }),
  addInputRules() {
    // `$x^2$` typed in the text; "5 $ and 6 $" is not taken for a formula.
    return [
      new InputRule({
        find: /(?:^|[\s(])\$([^$\s](?:[^$]*[^$\s])?)\$$/,
        handler: ({ state, range, match }) => {
          const latex = match[1] ?? "";
          const start = range.from + (match[0].length - latex.length - 2);
          state.tr.replaceWith(start, range.to, this.type.create({ latex }));
        },
      }),
    ];
  },
});

const MathBlock = Node.create({
  name: "mathBlock",
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  addAttributes: () => latexAttribute,
  parseHTML: () => [{ tag: 'div[data-type="math-block"]' }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes({ "data-type": "math-block" }, HTMLAttributes),
  ],
  addNodeView: () => nodeView(MathView),
  addInputRules() {
    // `$$` then a space at the start of a paragraph.
    return [nodeInputRule({ find: /^\$\$\s$/, type: this.type })];
  },
});

const mathBlock: BlockDefinition = {
  type: "mathBlock",
  version: 1,
  extensions: [MathBlock],
  toMarkdown: (node) => `$$\n${latexOf(node.attrs?.latex)}\n$$`,
  plainText: (node) => latexOf(node.attrs?.latex),
  slash: [
    {
      id: "math-block",
      command: "math",
      title: msg("Formula"),
      description: msg("LaTeX equation, on its own line"),
      keywords: [msg("math"), msg("formula"), msg("equation"), "latex", "katex"],
      icon: Sigma,
      group: msg("Other blocks"),
      run: (editor, range) =>
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent({ type: "mathBlock", attrs: { latex: "" } })
          .run(),
    },
  ],
};

const mathInline: BlockDefinition = {
  type: "mathInline",
  version: 1,
  extensions: [MathInline],
  toMarkdown: (node) => `$${latexOf(node.attrs?.latex)}$`,
  plainText: (node) => latexOf(node.attrs?.latex),
  slash: [
    {
      id: "math-inline",
      command: "math-inline",
      title: msg("Inline formula"),
      description: msg("LaTeX equation within the text (or type $x^2$)"),
      keywords: [msg("math"), msg("formula"), msg("equation"), "latex", "katex", msg("inline")],
      icon: Radical,
      group: msg("Other blocks"),
      run: (editor, range) =>
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent({ type: "mathInline", attrs: { latex: "" } })
          .run(),
    },
  ],
};

export const mathBlocks: readonly BlockDefinition[] = [mathBlock, mathInline];
