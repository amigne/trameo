/**
 * "Template content" block (#347): in a row of a database, the template the database names,
 * filled with the row's values. The block stores nothing but its place; the application
 * draws the rendered template inside it, read-only (`RowTemplateHost`), and the server
 * renders it again for exports, search and the assistant (`documents/row_template.py`).
 */
import { mergeAttributes, Node } from "@tiptap/core";
import { type NodeViewProps, NodeViewWrapper, ReactNodeViewRenderer } from "@tiptap/react";
import { type BlockDefinition, rowTemplateHostOf, TEMPLATE_CONTENT } from "@trameo/editor";
import { LayoutTemplate } from "lucide-react";
import { msg, t } from "./i18n.ts";

function TemplateContentNode({ editor, selected }: NodeViewProps) {
  const host = rowTemplateHostOf(editor);
  const Embed = host?.Embed;
  const pageId = host?.pageId ?? "";
  return (
    <NodeViewWrapper
      className="trameo-template-content"
      data-selected={selected || undefined}
      contentEditable={false}
    >
      <div className="trameo-template-content-label" aria-hidden>
        <LayoutTemplate size={12} />
        {t("Template content")}
      </div>
      {Embed ? (
        <Embed parent={editor} pageId={pageId} />
      ) : (
        <p className="trameo-template-content-note">
          {t("This block shows content only in a row of a database with a template.")}
        </p>
      )}
    </NodeViewWrapper>
  );
}

export const TemplateContent = Node.create({
  name: TEMPLATE_CONTENT,
  group: "block",
  atom: true,
  selectable: true,
  draggable: true,
  parseHTML: () => [{ tag: "div[data-template-content]" }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes(HTMLAttributes, {
      "data-template-content": "",
      class: "trameo-template-content",
    }),
  ],
  // The rendered content inside is read-only: its selection stays its own.
  addNodeView: () => ReactNodeViewRenderer(TemplateContentNode, { stopEvent: () => true }),
});

export const templateContent: BlockDefinition = {
  type: TEMPLATE_CONTENT,
  version: 1,
  extensions: [TemplateContent],
  // Rendered by the server once the page is read (exports, assistant); nothing here.
  toMarkdown: () => "",
  plainText: () => "",
  slash: [
    {
      id: "template-content",
      command: "template-content",
      title: msg("Template content"),
      description: msg("The template of the database, filled with this row's values"),
      keywords: [msg("template"), msg("database"), msg("row"), msg("generated")],
      icon: LayoutTemplate,
      group: msg("Other blocks"),
      isAvailable: (editor) => rowTemplateHostOf(editor) !== null && editor.isEditable,
      run: (editor, range) =>
        editor.chain().focus().deleteRange(range).insertContent({ type: TEMPLATE_CONTENT }).run(),
    },
  ],
};
