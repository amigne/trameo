/**
 * Comments on passages (ADR 0031). The application gives the editor a `CommentHost`: the
 * open threads and their anchors (Yjs relative positions in the page's fragment). The
 * editor draws them as decorations — nothing is written in the page — and turns a
 * selection into an anchor when someone comments it.
 */
import { type Editor, Extension } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { type EditorState, NodeSelection, Plugin, PluginKey } from "@tiptap/pm/state";
import { Decoration, DecorationSet } from "@tiptap/pm/view";
import {
  absolutePositionToRelativePosition,
  relativePositionToAbsolutePosition,
  ySyncPluginKey,
} from "@tiptap/y-tiptap";
import { MessageSquarePlus } from "lucide-react";
import * as Y from "yjs";
import type { ToolbarItem } from "./contract.ts";
import { t } from "./i18n.ts";

/** A passage: two Yjs relative positions (JSON) and the text they held. */
export interface PassageAnchor {
  readonly start: unknown;
  readonly end: unknown;
  readonly quote: string;
}

/** An open thread on a passage, to highlight. */
export interface AnchoredThread {
  readonly id: string;
  readonly start: unknown;
  readonly end: unknown;
}

export interface CommentHost {
  /** Open threads on a passage. */
  threads(): readonly AnchoredThread[];
  /** Thread shown in the panel (highlighted more), or null. */
  active(): string | null;
  /** Passage of the thread being written, highlighted too; null if none. */
  draft(): PassageAnchor | null;
  /** True if the reader may comment (owners, editors, commenters). */
  canComment(): boolean;
  /** Notifies a change of the above. */
  subscribe(listener: () => void): () => void;
  /** Starts a thread on a passage: the application shows where to write it. */
  start(anchor: PassageAnchor): void;
  /** Opens a thread, after a click on its passage. */
  open(threadId: string): void;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoComments: { host: CommentHost | null };
  }
}

export function commentHostOf(editor: Editor): CommentHost | null {
  return editor.storage.trameoComments?.host ?? null;
}

export const commentsKey = new PluginKey<DecorationSet>("trameoComments");

/** Where an anchor lies in the editor now: null if its passage was deleted (orphaned). */
export function anchorRange(
  state: EditorState,
  anchor: { start: unknown; end: unknown },
): { from: number; to: number } | null {
  const sync = ySyncPluginKey.getState(state);
  if (!sync?.binding || !anchor.start || !anchor.end) return null;
  try {
    const resolve = (json: unknown) =>
      relativePositionToAbsolutePosition(
        sync.doc,
        sync.type,
        Y.createRelativePositionFromJSON(json),
        sync.binding.mapping,
      );
    const from = resolve(anchor.start);
    const to = resolve(anchor.end);
    // Beyond the document: the editor has not shown the Yjs content yet.
    if (from === null || to === null || from >= to || to > state.doc.content.size) return null;
    return { from, to };
  } catch {
    return null;
  }
}

/** The anchor of the current selection (text, or a block selected with its handle). */
export function selectionAnchor(editor: Editor): PassageAnchor | null {
  const { state } = editor;
  const { from, to } = state.selection;
  const sync = ySyncPluginKey.getState(state);
  if (from === to || !sync?.binding) return null;
  const relative = (pos: number) =>
    Y.relativePositionToJSON(
      absolutePositionToRelativePosition(pos, sync.type, sync.binding.mapping),
    );
  const node = state.selection instanceof NodeSelection ? state.selection.node : null;
  const text = state.doc.textBetween(from, to, " ", " ").replace(/\s+/g, " ").trim();
  return {
    start: relative(from),
    end: relative(to),
    quote: (text || (node ? blockName(node) : "")).slice(0, 500),
  };
}

function blockName(node: PMNode): string {
  const name = node.type.name;
  return name === "image" ? t("Image") : name === "table" ? t("Table") : t("Block");
}

function decorations(state: EditorState, host: CommentHost): DecorationSet {
  const found: Decoration[] = [];
  const active = host.active();
  const add = (id: string | null, anchor: { start: unknown; end: unknown }) => {
    const range = anchorRange(state, anchor);
    if (!range) return;
    const current = id === null || id === active;
    const attrs = {
      class: current ? "trameo-comment trameo-comment-active" : "trameo-comment",
      ...(id ? { "data-thread": id } : {}),
    };
    found.push(Decoration.inline(range.from, range.to, attrs, { threadId: id }));
    // A whole block (image, table…): its outline.
    const node = state.doc.nodeAt(range.from);
    if (node && !node.isInline && range.from + node.nodeSize === range.to) {
      found.push(
        Decoration.node(range.from, range.to, {
          class: current ? "trameo-comment-block trameo-comment-active" : "trameo-comment-block",
        }),
      );
    }
  };
  for (const thread of host.threads()) add(thread.id, thread);
  const draft = host.draft();
  if (draft) add(null, draft);
  return found.length ? DecorationSet.create(state.doc, found) : DecorationSet.empty;
}

export const CommentSupport = Extension.create<{ host: CommentHost | null }>({
  name: "trameoComments",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
  addProseMirrorPlugins() {
    const host = this.options.host;
    if (!host) return [];
    return [
      new Plugin<DecorationSet>({
        key: commentsKey,
        state: {
          init: (_, state) => decorations(state, host),
          apply: (tr, previous, _old, state) =>
            tr.docChanged || tr.getMeta(commentsKey) ? decorations(state, host) : previous,
        },
        props: {
          decorations: (state) => commentsKey.getState(state),
          handleClick: (view, pos) => {
            const set = commentsKey.getState(view.state);
            const hit = set?.find(pos, pos).find((d) => d.spec.threadId);
            if (!hit) return false;
            host.open(hit.spec.threadId as string);
            return false;
          },
        },
        view: (view) => {
          const off = host.subscribe(() => {
            if (!view.isDestroyed) view.dispatch(view.state.tr.setMeta(commentsKey, true));
          });
          return { destroy: off };
        },
      }),
    ];
  },
});

/** Button of the formatting bar: comment the selected text or block. */
export function commentToolbarItem(host: CommentHost): ToolbarItem {
  return {
    id: "comment",
    get title() {
      return t("Comment");
    },
    icon: MessageSquarePlus,
    blocks: true,
    isActive: () => false,
    isAvailable: () => host.canComment(),
    run(editor) {
      const anchor = selectionAnchor(editor);
      if (anchor) host.start(anchor);
    },
  };
}
