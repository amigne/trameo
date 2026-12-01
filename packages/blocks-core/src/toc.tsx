/**
 * Sommaire : la liste des titres de la page, tenue à jour pendant la frappe. Un clic sur
 * une entrée amène au titre. Le bloc n'enregistre rien d'autre que sa place : la liste est
 * recalculée à l'affichage comme à l'export.
 */
import { type Editor, mergeAttributes, Node } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { type NodeViewProps, NodeViewWrapper, ReactNodeViewRenderer } from "@tiptap/react";
import {
  anchorOf,
  type BlockDefinition,
  type BlockNode,
  headingsOf,
  type MarkdownContext,
} from "@trameo/editor";
import { ListTree } from "lucide-react";
import { useEffect, useState } from "react";

export interface TocEntry {
  readonly text: string;
  readonly level: number;
  readonly anchor: string;
}

function liveEntries(doc: PMNode): TocEntry[] {
  const out: TocEntry[] = [];
  doc.descendants((node) => {
    if (node.type.name !== "heading") return true;
    const text = node.textContent.trim();
    if (text) {
      const level = Number(node.attrs.level ?? 1);
      out.push({ text, level: Number.isFinite(level) ? level : 1, anchor: anchorOf(text) });
    }
    return false;
  });
  return out;
}

function sameEntries(a: readonly TocEntry[], b: readonly TocEntry[]): boolean {
  return (
    a.length === b.length && a.every((e, i) => e.text === b[i]?.text && e.level === b[i]?.level)
  );
}

function useEntries(editor: Editor): TocEntry[] {
  const [entries, setEntries] = useState(() => liveEntries(editor.state.doc));
  useEffect(() => {
    const refresh = () =>
      setEntries((old) => {
        const next = liveEntries(editor.state.doc);
        return sameEntries(old, next) ? old : next;
      });
    refresh();
    editor.on("update", refresh);
    return () => {
      editor.off("update", refresh);
    };
  }, [editor]);
  return entries;
}

function TocView({ editor, selected }: NodeViewProps) {
  const entries = useEntries(editor);
  const top = Math.min(...entries.map((e) => e.level));
  return (
    <NodeViewWrapper
      as="nav"
      className="trameo-toc"
      aria-label="Sommaire"
      data-selected={selected || undefined}
      contentEditable={false}
    >
      {entries.length === 0 ? (
        <p className="trameo-toc-empty">
          Le sommaire listera les titres de la page dès qu'elle en aura.
        </p>
      ) : (
        <ol className="trameo-toc-list">
          {entries.map((entry, index) => (
            <li
              // biome-ignore lint/suspicious/noArrayIndexKey: deux titres peuvent avoir le même texte.
              key={`${entry.anchor}-${index}`}
              style={{ paddingInlineStart: `${(entry.level - top) * 1.25}em` }}
              data-level={entry.level}
            >
              <a
                className="trameo-toc-link"
                href={`#${entry.anchor}`}
                onClick={(event) => {
                  if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0)
                    return;
                  event.preventDefault();
                  editor.commands.revealAnchor(entry.anchor);
                }}
              >
                {entry.text}
              </a>
            </li>
          ))}
        </ol>
      )}
    </NodeViewWrapper>
  );
}

export const TableOfContents = Node.create({
  name: "tableOfContents",
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  parseHTML: () => [{ tag: 'nav[data-type="table-of-contents"]' }],
  renderHTML: ({ HTMLAttributes }) => [
    "nav",
    mergeAttributes(HTMLAttributes, { "data-type": "table-of-contents", class: "trameo-toc" }),
  ],
  addNodeView: () => ReactNodeViewRenderer(TocView),
});

/**
 * Sommaire en Markdown : liste à puces de liens vers les ancres, indentée par niveau à
 * partir du titre le plus haut. Un document sans titre ne donne rien.
 */
export function tocMarkdown(doc: BlockNode, ctx: MarkdownContext): string {
  const entries = headingsOf(doc);
  if (entries.length === 0) return "";
  const top = Math.min(...entries.map((e) => e.level));
  return entries
    .map((e) => `${"  ".repeat(e.level - top)}- [${ctx.escape(e.text)}](#${e.anchor})`)
    .join("\n");
}

export const tableOfContents: BlockDefinition = {
  type: "tableOfContents",
  version: 1,
  extensions: [TableOfContents],
  // La conversion n'a que le nœud : le document entier lui est passé par `ctx.root`.
  toMarkdown: (_node, ctx) => (ctx.root ? tocMarkdown(ctx.root, ctx) : ""),
  plainText: () => "",
  slash: [
    {
      id: "table-of-contents",
      command: "toc",
      title: "Sommaire",
      description: "La liste des titres de la page",
      keywords: ["sommaire", "table des matières", "toc", "titres", "plan", "index"],
      icon: ListTree,
      group: "Autres blocs",
      // Un paragraphe vide après le sommaire, pour continuer à écrire en dessous.
      run: (editor, range) =>
        editor
          .chain()
          .focus()
          .deleteRange(range)
          .insertContent([{ type: "tableOfContents" }, { type: "paragraph" }])
          .run(),
    },
  ],
};
