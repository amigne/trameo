/**
 * Footnotes (ADR 0009): a node in the text that carries its note. Numbers are computed
 * when displayed, in the page's order; the Markdown export adds the definitions at the
 * end of the document (`ctx.footnote`).
 */
import { mergeAttributes, Node } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { type NodeViewProps, NodeViewWrapper } from "@tiptap/react";
import type { BlockDefinition } from "@trameo/editor";
import { nodeView, useEditable } from "@trameo/editor";
import { Footprints } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { msg, t } from "./i18n.ts";

function noteOf(value: unknown): string {
  return typeof value === "string" ? value : "";
}

const numbersKey = new PluginKey<DecorationSet>("trameoFootnoteNumbers");

/** Numbers the notes in the document's order, on every change. */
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
        aria-label={
          note
            ? t("Note {{number}}: {{text}}", { number, text: note })
            : t("Note {{number}}", { number })
        }
        aria-expanded={open}
        title={note || t("Empty note")}
        onClick={() => setOpen((o) => !o)}
      >
        {number}
      </button>
      {open && (
        <span
          className="trameo-footnote-popover"
          role="dialog"
          aria-label={t("Note {{number}}", { number })}
        >
          {editable ? (
            <textarea
              ref={area}
              value={draft}
              rows={3}
              placeholder={t("Note text")}
              aria-label={t("Text of note {{number}}", { number })}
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
            <span className="trameo-footnote-text">{note || t("Empty note")}</span>
          )}
        </span>
      )}
    </NodeViewWrapper>
  );
}

const Footnote = Node.create({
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
  addNodeView: () => nodeView(FootnoteView, { as: "span" }),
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
      title: msg("Footnote"),
      description: msg("A numbered note, at the end of the page when exported"),
      keywords: [msg("note"), msg("footnote"), msg("reference")],
      icon: Footprints,
      group: msg("Other blocks"),
      run: (editor, range) => {
        // "word /note": the note reference sticks to the word, without the space typed before "/".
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
