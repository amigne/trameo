/**
 * Bloc importé (ADR 0010) : la source brute de ce que l'import n'a pas su convertir
 * (HTML, en-tête YAML, base de données en CSV…). Rien n'est perdu ; la source s'affiche
 * comme du texte, jamais interprétée.
 */
import { mergeAttributes, Node } from "@tiptap/core";
import { type NodeViewProps, NodeViewWrapper, ReactNodeViewRenderer } from "@tiptap/react";
import type { BlockDefinition } from "@trameo/editor";
import { useEditable } from "@trameo/editor";
import { Check, ChevronRight, Code2, Copy, FileInput } from "lucide-react";
import { useEffect, useState } from "react";
import { copyText } from "./clipboard.ts";

/** Formats dont la source est du Markdown valide telle quelle, à l'export. */
const RAW_FORMATS = new Set(["markdown", "html"]);

const FORMAT_LABELS: Record<string, string> = {
  markdown: "Markdown",
  html: "HTML",
  yaml: "YAML",
  csv: "CSV",
  json: "JSON",
};

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function optional(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

export function formatLabel(format: string): string {
  return FORMAT_LABELS[format] ?? (format ? format.toUpperCase() : "Texte");
}

function ImportedView({ node, editor, getPos, deleteNode }: NodeViewProps) {
  const format = text(node.attrs.format);
  const source = text(node.attrs.source);
  const origin = optional(node.attrs.origin);
  const label = optional(node.attrs.label);
  const lines = source.split("\n").length;
  const [open, setOpen] = useState(lines <= 12);
  const [copied, setCopied] = useState(false);
  const editable = useEditable(editor);

  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 2000);
    return () => window.clearTimeout(timer);
  }, [copied]);

  const toCode = () => {
    const pos = getPos();
    if (typeof pos !== "number") return;
    editor
      .chain()
      .focus()
      .insertContentAt(
        { from: pos, to: pos + node.nodeSize },
        {
          type: "codeBlock",
          attrs: { language: format || null },
          content: source ? [{ type: "text", text: source }] : [],
        },
      )
      .run();
  };

  return (
    <NodeViewWrapper className="trameo-imported" data-open={open || undefined}>
      <div className="trameo-imported-head" contentEditable={false}>
        <button
          type="button"
          className="trameo-imported-toggle"
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
        >
          <ChevronRight size={14} strokeWidth={2} className="trameo-imported-chevron" />
          <FileInput size={15} strokeWidth={1.75} aria-hidden />
          <span className="trameo-imported-title">{label ?? "Contenu importé"}</span>
          <span className="trameo-imported-meta">
            {formatLabel(format)}
            {origin ? ` · ${origin}` : ""}
            {open ? "" : ` · ${lines} ligne${lines > 1 ? "s" : ""}`}
          </span>
        </button>
        <span className="trameo-imported-tools">
          <button
            type="button"
            className="trameo-code-tool"
            aria-label={copied ? "Source copiée" : "Copier la source"}
            title="Copier la source"
            onClick={async () => setCopied(await copyText(source))}
          >
            {copied ? <Check size={14} strokeWidth={2} /> : <Copy size={14} strokeWidth={2} />}
          </button>
          {editable && (
            <button
              type="button"
              className="trameo-code-tool"
              aria-label="Transformer en bloc de code"
              title="Transformer en bloc de code"
              onClick={toCode}
            >
              <Code2 size={14} strokeWidth={2} />
            </button>
          )}
          {editable && (
            <button
              type="button"
              className="trameo-code-tool"
              aria-label="Supprimer le contenu importé"
              title="Supprimer"
              onClick={() => deleteNode()}
            >
              ×
            </button>
          )}
        </span>
      </div>
      {open && (
        // Retours à la ligne gardés : la vue de TipTap impose `white-space: normal` autour.
        <pre
          className="trameo-imported-source"
          contentEditable={false}
          style={{ whiteSpace: "pre-wrap" }}
        >
          {source}
        </pre>
      )}
    </NodeViewWrapper>
  );
}

export const ImportedBlock = Node.create({
  name: "importedBlock",
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  addAttributes() {
    const attr = (name: string, fallback: string | null) => ({
      default: fallback,
      parseHTML: (element: HTMLElement) => element.getAttribute(`data-${name}`) ?? fallback,
      renderHTML: (attributes: Record<string, unknown>) =>
        attributes[name] == null ? {} : { [`data-${name}`]: String(attributes[name]) },
    });
    return {
      format: attr("format", ""),
      source: attr("source", ""),
      origin: attr("origin", null),
      label: attr("label", null),
    };
  },
  parseHTML: () => [{ tag: 'div[data-type="imported-block"]' }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes({ "data-type": "imported-block" }, HTMLAttributes),
  ],
  addNodeView: () => ReactNodeViewRenderer(ImportedView),
});

export const importedBlock: BlockDefinition = {
  type: "importedBlock",
  version: 1,
  extensions: [ImportedBlock],
  toMarkdown: (node) => {
    const format = text(node.attrs?.format);
    const source = text(node.attrs?.source);
    if (RAW_FORMATS.has(format)) return source;
    const language = /^[A-Za-z0-9+_-]{0,20}$/.test(format) ? format : "";
    let fence = "```";
    while (source.includes(fence)) fence += "`";
    return `${fence}${language}\n${source}\n${fence}`;
  },
  plainText: (node) => text(node.attrs?.source),
};
