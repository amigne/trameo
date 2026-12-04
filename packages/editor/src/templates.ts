/**
 * Templates offered by the slash menu (#19): the application lists the templates of the
 * workspace and gives the content of one, ready to insert (inheritance expanded,
 * variables filled).
 */
import type { Editor, Range } from "@tiptap/core";
import { LayoutTemplate } from "lucide-react";
import type { BlockNode, SlashItem } from "./contract.ts";

export interface TemplateRef {
  readonly id: string;
  readonly title: string;
}

export interface TemplateHost {
  list(): readonly TemplateRef[];
  /** Blocks of the template, as ProseMirror JSON. */
  content(id: string): Promise<readonly BlockNode[]>;
}

/** One slash entry per template, in a « Modèles » group. */
export function templateSlashItems(host: TemplateHost | null): SlashItem[] {
  if (!host) return [];
  return host.list().map((template) => ({
    id: `template:${template.id}`,
    command: "template",
    title: template.title,
    description: "Insérer le contenu de ce modèle",
    keywords: ["modèle", "template"],
    icon: LayoutTemplate,
    group: "Modèles",
    isAvailable: (editor: Editor) => editor.isEditable,
    run(editor: Editor, range: Range) {
      // The typed « /… » goes at once; the blocks follow when read.
      editor.chain().focus().deleteRange(range).run();
      const at = range.from;
      void host.content(template.id).then((blocks) => {
        if (editor.isDestroyed || blocks.length === 0) return;
        editor
          .chain()
          .focus()
          .insertContentAt(Math.min(at, editor.state.doc.content.size), [...blocks])
          .run();
      });
    },
  }));
}
