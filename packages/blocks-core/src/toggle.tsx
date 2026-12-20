/**
 * Toggle block (ADR 0009): an always visible title, a content that folds. Opening or
 * closing the block writes nothing into the page (`persist: false`): a reader can do it,
 * and each person sees the page their own way.
 */
import { Details, DetailsContent, DetailsSummary } from "@tiptap/extension-details";
import type { BlockDefinition, BlockNode, MarkdownContext } from "@trameo/editor";
import { ChevronsDownUp } from "lucide-react";
import { msg } from "./i18n.ts";
import { summaryHtml } from "./summary.ts";

function child(node: BlockNode, type: string): BlockNode | undefined {
  return (node.content ?? []).find((c) => c.type === type);
}

function summaryMarkdown(node: BlockNode, ctx: MarkdownContext): string {
  const summary = child(node, "detailsSummary");
  return summary ? summaryHtml(ctx.inline(summary)) : "";
}

export const details: BlockDefinition = {
  type: "details",
  version: 1,
  extensions: [
    Details.configure({
      persist: false,
      openClassName: "is-open",
      HTMLAttributes: { class: "trameo-details" },
    }),
  ],
  toMarkdown: (node, ctx) => {
    const content = child(node, "detailsContent");
    const body = content ? ctx.blocks(content.content) : "";
    const head = `<details>\n<summary>${summaryMarkdown(node, ctx)}</summary>`;
    return body === "" ? `${head}\n\n</details>` : `${head}\n\n${body}\n\n</details>`;
  },
  slash: [
    {
      id: "toggle",
      command: "toggle",
      title: msg("Toggle block"),
      description: msg("A heading, and content that folds"),
      keywords: [
        msg("toggle"),
        msg("collapsible"),
        "details",
        msg("accordion"),
        msg("expand"),
        msg("collapse"),
      ],
      icon: ChevronsDownUp,
      group: msg("Other blocks"),
      run: (editor, range) => editor.chain().focus().deleteRange(range).setDetails().run(),
    },
  ],
};

export const detailsSummary: BlockDefinition = {
  type: "detailsSummary",
  version: 1,
  extensions: [DetailsSummary],
  toMarkdown: (node, ctx) => ctx.inline(node),
};

export const detailsContent: BlockDefinition = {
  type: "detailsContent",
  version: 1,
  extensions: [DetailsContent],
  toMarkdown: (node, ctx) => ctx.blocks(node.content),
};

export const toggleBlocks: readonly BlockDefinition[] = [details, detailsSummary, detailsContent];
