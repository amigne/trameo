/**
 * Formules mathématiques (ADR 0009), en bloc et dans le texte, écrites en LaTeX.
 * KaTeX (≈ 250 Ko et ses polices) n'est téléchargé qu'à la première formule affichée.
 */
import { InputRule, mergeAttributes, Node, nodeInputRule } from "@tiptap/core";
import { type NodeViewProps, NodeViewWrapper, ReactNodeViewRenderer } from "@tiptap/react";
import type { BlockDefinition } from "@trameo/editor";
import { useEditable } from "@trameo/editor";
import { Radical, Sigma } from "lucide-react";
import { useEffect, useRef, useState } from "react";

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

/** KaTeX, une fois chargé ; le composant se redessine à son arrivée. */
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

function latexOf(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function Rendered({ latex, display }: { latex: string; display: boolean }) {
  const katex = useKatex();
  if (latex.trim() === "") {
    return <span className="trameo-math-empty">{display ? "Formule vide" : "formule"}</span>;
  }
  if (!katex) return <code className="trameo-math-source">{latex}</code>;
  const html = katex.renderToString(latex, {
    displayMode: display,
    throwOnError: false,
    strict: "ignore",
    trust: false,
    output: "htmlAndMathml",
  });
  // KaTeX produit son propre HTML, sans script ni lien (`trust: false`).
  // biome-ignore lint/security/noDangerouslySetInnerHtml: rendu de KaTeX, voir ci-dessus.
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
        aria-label="Formule en LaTeX"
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
        {display ? "Ctrl+Entrée pour valider, Échap pour annuler" : "Entrée pour valider"}
      </span>
    </span>
  );
}

function MathView({ node, updateAttributes, editor, selected, getPos }: NodeViewProps) {
  const display = node.type.name === "mathBlock";
  const latex = latexOf(node.attrs.latex);
  const editable = useEditable(editor);
  // Une formule tout juste insérée s'ouvre en édition.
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
          title={editable ? "Modifier la formule" : latex}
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

export const MathInline = Node.create({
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
  addNodeView: () => ReactNodeViewRenderer(MathView, { as: "span" }),
  addInputRules() {
    // `$x^2$` tapé dans le texte ; « 5 $ et 6 $ » n'est pas pris pour une formule.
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

export const MathBlock = Node.create({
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
  addNodeView: () => ReactNodeViewRenderer(MathView),
  addInputRules() {
    // `$$` puis espace en début de paragraphe.
    return [nodeInputRule({ find: /^\$\$\s$/, type: this.type })];
  },
});

export const mathBlock: BlockDefinition = {
  type: "mathBlock",
  version: 1,
  extensions: [MathBlock],
  toMarkdown: (node) => `$$\n${latexOf(node.attrs?.latex)}\n$$`,
  plainText: (node) => latexOf(node.attrs?.latex),
  slash: [
    {
      id: "math-block",
      command: "math",
      title: "Formule",
      description: "Équation en LaTeX, sur sa propre ligne",
      keywords: ["maths", "formule", "équation", "latex", "katex", "math"],
      icon: Sigma,
      group: "Autres blocs",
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

export const mathInline: BlockDefinition = {
  type: "mathInline",
  version: 1,
  extensions: [MathInline],
  toMarkdown: (node) => `$${latexOf(node.attrs?.latex)}$`,
  plainText: (node) => latexOf(node.attrs?.latex),
  slash: [
    {
      id: "math-inline",
      command: "math-inline",
      title: "Formule dans le texte",
      description: "Équation en LaTeX au fil du texte (ou tapez $x^2$)",
      keywords: ["maths", "formule", "équation", "latex", "katex", "math", "inline"],
      icon: Radical,
      group: "Autres blocs",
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
