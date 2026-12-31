/**
 * Proposals of the assistant on a passage or a page (ADR 0032, #79). The blocks it would
 * replace are struck through and the proposal is shown right after them, in an element the
 * application fills; nothing is written to the page until the person accepts, so the
 * others see nothing.
 *
 * - The passage is whole top-level blocks: the ones the selection touches, or the page.
 * - It is kept as Yjs relative positions, so it follows the edits made around it, by the
 *   person or by others. An edit inside it, by anyone, makes the proposal outdated: it can
 *   no longer be accepted, only asked again on the current text or dropped.
 * - Accepting replaces the passage in one transaction of the person's editor, which they
 *   can undo like any edit of theirs.
 * - An image (#80) is proposed the same way in place of an empty paragraph, where the
 *   caret is: nothing is struck through, the image goes there if accepted.
 */
import { type Editor, Extension, type Range } from "@tiptap/core";
import type { Fragment, Node as PMNode } from "@tiptap/pm/model";
import { type EditorState, Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import { absolutePositionToRelativePosition, ySyncPluginKey } from "@tiptap/y-tiptap";
import { ImagePlus, Sparkles } from "lucide-react";
import * as Y from "yjs";
import { anchorRange } from "./comments.ts";
import type { SlashItem, ToolbarItem } from "./contract.ts";
import { t } from "./i18n.ts";
import { insertable } from "./marks.ts";

/** What the application offers: whether the reader may have text edited, and the dialog. */
export interface EditHost {
  /** True if the reader may change the page and use the assistant here. */
  canEdit(): boolean;
  /** Opens the choice of the edit for the selection or the page. */
  edit(scope: EditScope): void;
  /** True if the reader may change the page and have images generated here. */
  canGenerateImage(): boolean;
  /** Opens the description of an image to generate where the caret is. */
  generateImage(): void;
}

/**
 * Blocks and inline nodes that come back the same from Markdown: the assistant edits only
 * passages made of them. Files, databases, synced blocks, mentions… would be lost.
 */
const EDITABLE = new Set([
  "paragraph",
  "heading",
  "text",
  "hardBreak",
  "bulletList",
  "orderedList",
  "listItem",
  "taskList",
  "taskItem",
  "blockquote",
  "codeBlock",
  "horizontalRule",
  "table",
  "tableRow",
  "tableHeader",
  "tableCell",
  "callout",
  "mathBlock",
  "mathInline",
  "footnote",
  "pageLink",
]);

export type EditScope = "selection" | "page";

/** The passage an edit would replace, as the editor has it now. */
export interface EditTarget {
  readonly from: number;
  readonly to: number;
  /** The blocks of the passage (ProseMirror JSON), to turn into Markdown. */
  readonly blocks: unknown[];
}

/**
 * The passage of an edit: the top-level blocks the selection touches (the block of the
 * caret if nothing is selected), or every block of the page. `unsupported`: it holds
 * blocks the assistant cannot edit; `empty`: there is no text to edit.
 */
export function editTarget(
  state: EditorState,
  scope: EditScope,
): EditTarget | "unsupported" | "empty" {
  const { doc } = state;
  let from = 0;
  let to = doc.content.size;
  if (scope === "selection") {
    const { from: start, to: end } = state.selection;
    let first = -1;
    let last = -1;
    doc.forEach((node, offset) => {
      const nodeEnd = offset + node.nodeSize;
      const touched =
        start === end ? start >= offset && start <= nodeEnd : start < nodeEnd && end > offset;
      if (!touched) return;
      if (first < 0) first = offset;
      last = nodeEnd;
    });
    if (first < 0) return "empty";
    from = first;
    to = last;
  }
  const slice = doc.slice(from, to).content;
  if (!slice.textBetween(0, slice.size, "\n", " ").trim()) return "empty";
  let supported = true;
  slice.descendants((node) => {
    if (!EDITABLE.has(node.type.name)) supported = false;
    return supported;
  });
  if (!supported) return "unsupported";
  const blocks: unknown[] = [];
  slice.forEach((node) => {
    blocks.push(node.toJSON());
  });
  return { from, to, blocks };
}

/**
 * Where a generated image would go: the empty paragraph of the caret, or a new empty
 * paragraph after the block of the caret (an edit of the page). Null: no place here.
 */
export function imageTarget(editor: Editor): EditTarget | null {
  const { state } = editor;
  const { $from } = state.selection;
  const paragraph = state.schema.nodes.paragraph;
  if (!paragraph) return null;
  if ($from.parent.type === paragraph && $from.parent.content.size === 0) {
    const from = $from.before();
    return { from, to: from + $from.parent.nodeSize, blocks: [] };
  }
  const at = $from.parent.isTextblock ? $from.after() : state.selection.to;
  try {
    const tr = state.tr.insert(at, paragraph.create());
    if (tr.doc.nodeAt(at)?.type !== paragraph) return null;
    editor.view.dispatch(tr);
  } catch {
    return null;
  }
  return { from: at, to: at + 2, blocks: [] };
}

/** Where a proposal stands: its passage now (null if it was deleted), and whether it changed. */
export interface ProposalStatus {
  readonly range: { from: number; to: number } | null;
  readonly outdated: boolean;
}

interface ProposalState {
  readonly start: unknown;
  readonly end: unknown;
  /** The Yjs items of the blocks of the passage: once all are deleted, it is gone. */
  readonly blocks: readonly Y.ID[];
  /** The passage when the proposal was asked for. */
  readonly original: Fragment;
  /** Filled by the application (the proposal and its buttons). */
  readonly element: HTMLElement;
  readonly onChange: (status: ProposalStatus) => void;
  readonly status: ProposalStatus;
}

const proposalKey = new PluginKey<ProposalState | null>("trameoAiProposal");

type Meta = { show: Omit<ProposalState, "status"> } | { clear: true } | { status: ProposalStatus };

function statusOf(
  state: EditorState,
  proposal: Omit<ProposalState, "status">,
  was: boolean,
): ProposalStatus {
  // A deleted passage resolves to the next blocks: it must not be taken for them.
  const gone = proposal.blocks.length > 0 && proposal.blocks.every((id) => deletedBlock(state, id));
  const range = gone ? null : anchorRange(state, proposal);
  const outdated =
    was || range === null || !state.doc.slice(range.from, range.to).content.eq(proposal.original);
  return { range, outdated };
}

/** True if a block was deleted (by anyone). */
function deletedBlock(state: EditorState, id: Y.ID): boolean {
  const sync = ySyncPluginKey.getState(state);
  if (!sync?.doc) return false;
  try {
    return Y.getItem(sync.doc.store, id).deleted;
  } catch {
    return true;
  }
}

function sameStatus(a: ProposalStatus, b: ProposalStatus): boolean {
  return (
    a.outdated === b.outdated && a.range?.from === b.range?.from && a.range?.to === b.range?.to
  );
}

function decorations(state: EditorState, proposal: ProposalState | null): DecorationSet {
  const range = proposal?.status.range;
  if (!proposal || !range) return DecorationSet.empty;
  const found: Decoration[] = [];
  state.doc.nodesBetween(range.from, range.to, (node: PMNode, pos: number) => {
    // An empty paragraph (the place of an image) has nothing to strike through.
    if (pos >= range.from && pos + node.nodeSize <= range.to && node.content.size > 0) {
      found.push(
        Decoration.node(pos, pos + node.nodeSize, {
          class: proposal.status.outdated
            ? "trameo-ai-removed trameo-ai-outdated"
            : "trameo-ai-removed",
        }),
      );
    }
    return false;
  });
  found.push(
    Decoration.widget(range.to, proposal.element, {
      side: 1,
      key: "trameo-ai-proposal",
      ignoreSelection: true,
      stopEvent: () => true,
    }),
  );
  return DecorationSet.create(state.doc, found);
}

export const AiProposals = Extension.create<{ host: EditHost | null }>({
  name: "trameoAiProposals",
  addOptions() {
    return { host: null };
  },
  addProseMirrorPlugins() {
    return [
      new Plugin<ProposalState | null>({
        key: proposalKey,
        state: {
          init: () => null,
          apply: (tr, previous, _old, state) => {
            const meta = tr.getMeta(proposalKey) as Meta | undefined;
            if (meta && "clear" in meta) return null;
            if (meta && "show" in meta) {
              return { ...meta.show, status: statusOf(state, meta.show, false) };
            }
            if (!previous) return null;
            if (meta && "status" in meta) return { ...previous, status: meta.status };
            if (!tr.docChanged || !previous.status.range) return previous;
            // Until the view has synced this change to Yjs (see `update` below), the
            // passage follows the change itself.
            const { from, to } = previous.status.range;
            const range = { from: tr.mapping.map(from, 1), to: tr.mapping.map(to, -1) };
            return {
              ...previous,
              status: {
                range: range.from < range.to ? range : null,
                outdated: previous.status.outdated,
              },
            };
          },
        },
        props: {
          decorations: (state) => decorations(state, proposalKey.getState(state) ?? null),
        },
        view: () => ({
          // After the collaboration plugin has written the change to Yjs: the passage is
          // found again from its relative positions, and compared with its first text.
          update: (view, before) => {
            const now = proposalKey.getState(view.state);
            if (!now) return;
            const was = proposalKey.getState(before);
            if (view.state.doc !== before.doc) {
              const status = statusOf(view.state, now, now.status.outdated);
              if (!sameStatus(status, now.status)) {
                view.dispatch(
                  view.state.tr
                    .setMeta(proposalKey, { status } satisfies Meta)
                    .setMeta("addToHistory", false),
                );
                return;
              }
            }
            if (
              now !== was &&
              (!was || !sameStatus(now.status, was.status) || now.element !== was.element)
            ) {
              now.onChange(now.status);
            }
          },
        }),
      }),
    ];
  },
});

/**
 * Shows a proposal for a passage: its blocks struck through, then `element`. `onChange`
 * reports where it stands after each change of the page. False: the editor cannot anchor it.
 */
export function showProposal(
  editor: Editor,
  target: EditTarget,
  element: HTMLElement,
  onChange: (status: ProposalStatus) => void,
): boolean {
  const { state } = editor;
  const sync = ySyncPluginKey.getState(state);
  if (!sync?.binding) return false;
  const relative = (pos: number) =>
    Y.relativePositionToJSON(
      absolutePositionToRelativePosition(pos, sync.type, sync.binding.mapping),
    );
  // The top-level blocks of the editor are the children of the Yjs fragment, in order.
  const starts: Y.ID[] = [];
  state.doc.forEach((node, offset, index) => {
    if (offset < target.from || offset + node.nodeSize > target.to) return;
    const id = (sync.type.get(index) as { _item?: { id: Y.ID } | null } | undefined)?._item?.id;
    if (id) starts.push(id);
  });
  const meta: Meta = {
    show: {
      start: relative(target.from),
      end: relative(target.to),
      blocks: starts,
      original: state.doc.slice(target.from, target.to).content,
      element,
      onChange,
    },
  };
  editor.view.dispatch(state.tr.setMeta(proposalKey, meta).setMeta("addToHistory", false));
  const shown = proposalKey.getState(editor.view.state);
  if (shown) onChange(shown.status);
  return true;
}

/** Removes the proposal, if any. */
export function clearProposal(editor: Editor): void {
  if (editor.isDestroyed || !proposalKey.getState(editor.state)) return;
  editor.view.dispatch(
    editor.state.tr
      .setMeta(proposalKey, { clear: true } satisfies Meta)
      .setMeta("addToHistory", false),
  );
}

/** The current passage of the proposal, as it stands now (to ask again). */
export function proposalTarget(editor: Editor): EditTarget | null {
  const proposal = proposalKey.getState(editor.state);
  const range = proposal?.status.range;
  if (!range) return null;
  const blocks: unknown[] = [];
  editor.state.doc.slice(range.from, range.to).content.forEach((node) => {
    blocks.push(node.toJSON());
  });
  return { ...range, blocks };
}

/**
 * Accepts the proposal: its passage replaced by `blocks` in one transaction. `outdated`:
 * the passage changed meanwhile; `invalid`: blocks this editor cannot show. Nothing is
 * changed then.
 */
export function acceptProposal(
  editor: Editor,
  blocks: unknown[],
): "accepted" | "outdated" | "invalid" {
  const proposal = proposalKey.getState(editor.state);
  const range = proposal?.status.range;
  if (!proposal || !range || proposal.status.outdated) return "outdated";
  if (editor.isDestroyed || !editor.isEditable) return "invalid";
  let content: Fragment;
  try {
    const doc = editor.schema.nodeFromJSON({ type: "doc", content: insertable(blocks) });
    doc.check();
    content = doc.content;
  } catch {
    return "invalid";
  }
  let tr: ReturnType<typeof editor.state.tr.replaceWith>;
  try {
    tr = editor.state.tr
      .replaceWith(range.from, range.to, content)
      .setMeta(proposalKey, { clear: true } satisfies Meta);
  } catch {
    // Blocks this place cannot hold (an image inside a heading, for example).
    return "invalid";
  }
  editor.view.dispatch(tr.scrollIntoView());
  editor.commands.focus(range.from + content.size);
  return "accepted";
}

/** Button of the formatting bar: edit the selected text or blocks with the assistant. */
export function editToolbarItem(host: EditHost): ToolbarItem {
  return {
    id: "assistant",
    get title() {
      return t("Edit with the assistant");
    },
    icon: Sparkles,
    blocks: true,
    isActive: () => false,
    isAvailable: () => host.canEdit(),
    run: () => host.edit("selection"),
  };
}

/** "/assistant": edit the page with the assistant. */
export function editSlashItem(host: EditHost): SlashItem {
  return {
    id: "assistant-edit",
    command: "assistant",
    get title() {
      return t("Edit the page with the assistant");
    },
    get description() {
      return t("Fix, shorten, translate or rework the page");
    },
    keywords: ["ai", "ia", "assistant"],
    icon: Sparkles,
    get group() {
      return t("Assistant");
    },
    isAvailable: () => host.canEdit(),
    run: (editor: Editor, range: Range) => {
      editor.chain().focus().deleteRange(range).run();
      host.edit("page");
    },
  };
}

/** "/image" of the assistant: generate an image where the caret is. */
export function imageSlashItem(host: EditHost): SlashItem {
  return {
    id: "assistant-image",
    command: "ai-image",
    get title() {
      return t("Generate an image with the assistant");
    },
    get description() {
      return t("An illustration drawn from a description");
    },
    keywords: ["ai", "ia", "assistant", "image", "picture", "illustration"],
    icon: ImagePlus,
    get group() {
      return t("Assistant");
    },
    isAvailable: () => host.canGenerateImage(),
    run: (editor: Editor, range: Range) => {
      editor.chain().focus().deleteRange(range).run();
      host.generateImage();
    },
  };
}
