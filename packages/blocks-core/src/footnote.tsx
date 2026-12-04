/**
 * Notes de bas de page (ADR 0009) : un nœud dans le texte qui porte sa note. Les numéros
 * sont calculés à l'affichage, dans l'ordre de la page ; l'export Markdown ajoute les
 * définitions en fin de document (`ctx.footnote`).
 */
import { mergeAttributes, Node } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { type NodeViewProps, NodeViewWrapper, ReactNodeViewRenderer } from "@tiptap/react";
import type { BlockDefinition } from "@trameo/editor";
import { useEditable } from "@trameo/editor";
import { Footprints } from "lucide-react";
import { useEffect, useRef, useState } from "react";

function noteOf(value: unknown): string {
  return typeof value === "string" ? value : "";
}

const numbersKey = new PluginKey<DecorationSet>("trameoFootnoteNumbers");

/** Numérote les notes dans l'ordre du document, à chaque modification. */
function numbering(type: string): Plugin<DecorationSet> {
  const build = (doc: import("@tiptap/pm/model").Node) => {
    const decorations: Decoration[] = [];
    let n = 0;
    doc.descendants((node, pos) => {
      if (node.type.name === type) {
        n += 1;
        decorations.push(Decoration.node(pos, pos + node.nodeSize, {}, { number: n }));
      }
      return true;
    });
    return DecorationSet.create(doc, decorations);
  };
  return new Plugin<DecorationSet>({
    key: numbersKey,
    state: {
      init: (_, state) => build(state.doc),
      apply: (tr, old) => (tr.docChanged ? build(tr.doc) : old),
    },
    props: { decorations: (state) => numbersKey.getState(state) },
  });
}

function FootnoteView({ node, updateAttributes, editor, decorations }: NodeViewProps) {
  const note = noteOf(node.attrs.note);
  const number =
    (decorations.find((d) => typeof d.spec?.number === "number")?.spec?.number as number) ?? 0;
  const editable = useEditable(editor);
  const [open, setOpen] = useState(editable && note === "");
  const [draft, setDraft] = useState(note);
  const root = useRef<HTMLSpanElement>(null);
  const area = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (!open) return;
    setDraft(note);
    area.current?.focus();
    const onDown = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as globalThis.Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open, note]);

  const save = (value: string) => {
    if (value !== note) updateAttributes({ note: value });
  };

  return (
    <NodeViewWrapper as="span" className="trameo-footnote" ref={root}>
      <button
        type="button"
        className="trameo-footnote-ref"
        aria-label={`Note ${number}${note ? ` : ${note}` : ""}`}
        aria-expanded={open}
        title={note || "Note vide"}
        onClick={() => setOpen((o) => !o)}
      >
        {number}
      </button>
      {open && (
        <span className="trameo-footnote-popover" role="dialog" aria-label={`Note ${number}`}>
          {editable ? (
            <textarea
              ref={area}
              value={draft}
              rows={3}
              placeholder="Texte de la note"
              aria-label={`Texte de la note ${number}`}
              onChange={(event) => setDraft(event.target.value)}
              onBlur={() => save(draft)}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  event.preventDefault();
                  setDraft(note);
                  setOpen(false);
                  editor.commands.focus();
                } else if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  save(draft);
                  setOpen(false);
                  editor.commands.focus();
                }
              }}
            />
          ) : (
            <span className="trameo-footnote-text">{note || "Note vide"}</span>
          )}
        </span>
      )}
    </NodeViewWrapper>
  );
}

export const Footnote = Node.create({
  name: "footnote",
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,
  addAttributes() {
    return {
      note: {
        default: "",
        parseHTML: (element) => element.getAttribute("data-note") ?? "",
        renderHTML: (attributes) => ({ "data-note": noteOf(attributes.note) }),
      },
    };
  },
  parseHTML: () => [{ tag: 'sup[data-type="footnote"]' }],
  renderHTML: ({ HTMLAttributes }) => [
    "sup",
    mergeAttributes({ "data-type": "footnote" }, HTMLAttributes),
  ],
  addNodeView: () => ReactNodeViewRenderer(FootnoteView, { as: "span" }),
  addProseMirrorPlugins() {
    return [numbering(this.name)];
  },
});

export const footnote: BlockDefinition = {
  type: "footnote",
  version: 1,
  extensions: [Footnote],
  toMarkdown: (node, ctx) => ctx.footnote(noteOf(node.attrs?.note)),
  plainText: (node) => {
    const note = noteOf(node.attrs?.note);
    return note === "" ? "" : ` ${note}`;
  },
  slash: [
    {
      id: "footnote",
      command: "footnote",
      title: "Note de bas de page",
      description: "Une note numérotée, en fin de page à l'export",
      keywords: ["note", "footnote", "bas de page", "référence", "renvoi"],
      icon: Footprints,
      group: "Autres blocs",
      run: (editor, range) => {
        // « mot /note » : l'appel de note se colle au mot, sans l'espace tapée avant « / ».
        const before =
          range.from > 1 ? editor.state.doc.textBetween(range.from - 1, range.from) : "";
        const from = before === " " ? range.from - 1 : range.from;
        editor
          .chain()
          .focus()
          .deleteRange({ from, to: range.to })
          .insertContent({ type: "footnote", attrs: { note: "" } })
          .run();
      },
    },
  ],
};
