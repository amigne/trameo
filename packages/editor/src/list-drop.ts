/**
 * Dropping a dragged list item (#31), as in Notion:
 *
 * - the vertical position of the pointer picks the gap between two items of the list (the upper
 *   half of an item's first line is before it, the lower half after it). ProseMirror's own
 *   choice depends on the position in the *text*, so over a short item the dragged one always
 *   landed after it;
 * - the horizontal position picks the nesting level, from a sibling of the item above (or of
 *   one of its ancestors) to a child of the item above. Dragging sideways without moving
 *   vertically indents or outdents the item in place.
 *
 * A line shows the place, starting at the indentation of the chosen level. The dragged item
 * keeps its own sub-items.
 */
import { Extension } from "@tiptap/core";
import { Fragment, type NodeType, type Node as PMNode, type Slice } from "@tiptap/pm/model";
import { NodeSelection, Plugin, PluginKey, type Transaction } from "@tiptap/pm/state";
import type { EditorView } from "@tiptap/pm/view";
import { isListItem, LIST_ITEM_TYPES } from "./handle.ts";

/** One item of a list tree, in document order. */
export interface ListLine {
  node: PMNode;
  pos: number;
  /** 0 for the items of the outermost list. */
  level: number;
  /** The item and its ancestor items, from level 0 to its own level. */
  chain: Array<{ node: PMNode; pos: number }>;
}

/** Where to insert a dropped item: at `pos`, wrapped in a new list of type `wrap` if set. */
export interface ListPlace {
  pos: number;
  wrap: NodeType | null;
}

/** A list: a node whose content is made of list items. */
const isList = (node: PMNode): boolean => {
  const first = node.type.contentMatch.defaultType;
  return !!first && LIST_ITEM_TYPES.includes(first.name);
};

/** The list item being dragged, when the drag is a single list item. */
export function draggedListItem(slice: Slice | null | undefined): PMNode | null {
  if (slice?.openStart !== 0 || slice.openEnd !== 0) return null;
  if (slice.content.childCount !== 1) return null;
  const node = slice.content.firstChild;
  return node && isListItem(node) ? node : null;
}

/**
 * Outermost list of the list tree around `pos`: lists nested directly in list items count as
 * one tree; a list inside another kind of block (callout, column) starts its own tree.
 */
export function listRootAt(doc: PMNode, pos: number): { node: PMNode; pos: number } | null {
  const $pos = doc.resolve(pos);
  let root: number | null = null;
  for (let depth = $pos.depth; depth > 0; depth--) {
    const node = $pos.node(depth);
    if (isList(node)) {
      if (root === null || root === depth + 2) root = depth;
      else break;
    } else if (!isListItem(node) && root !== null) break;
  }
  if (root === null) return null;
  return { node: $pos.node(root), pos: $pos.before(root) };
}

/** Items of a list tree in document order, leaving out the range `skip` (the dragged item). */
export function listLines(
  root: { node: PMNode; pos: number },
  skip: [number, number] = [-1, -1],
): ListLine[] {
  const lines: ListLine[] = [];
  const walk = (list: PMNode, listPos: number, level: number, chain: ListLine["chain"]) => {
    list.forEach((item, offset) => {
      const pos = listPos + 1 + offset;
      if (!isListItem(item) || (pos >= skip[0] && pos < skip[1])) return;
      const own = [...chain, { node: item, pos }];
      lines.push({ node: item, pos, level, chain: own });
      item.forEach((child, childOffset) => {
        if (isList(child)) walk(child, pos + 1 + childOffset, level + 1, own);
      });
    });
  };
  walk(root.node, root.pos, 0, []);
  return lines;
}

/** Levels allowed in gap `gap` (before line `gap`): no deeper than a child of the line above,
 * no shallower than the line below (which would otherwise change parent). */
export function levelRange(lines: readonly ListLine[], gap: number): [number, number] {
  const prev = lines[gap - 1];
  const next = lines[gap];
  return [next && prev ? next.level : 0, prev ? prev.level + 1 : 0];
}

/** Where an `item` dropped in gap `gap` at level `level` goes, or null if it cannot go there. */
export function listPlace(
  lines: readonly ListLine[],
  gap: number,
  level: number,
  item: PMNode,
  sourceList: NodeType,
  root: { node: PMNode; pos: number },
): ListPlace | null {
  const [min, max] = levelRange(lines, gap);
  if (level < min || level > max) return null;
  const prev = lines[gap - 1];
  if (!prev) {
    // Top of the tree: first item of the outermost list.
    return root.node.canReplaceWith(0, 0, item.type) ? { pos: root.pos + 1, wrap: null } : null;
  }
  if (level === prev.level + 1) {
    // Child of the item above: first item of its sub-list, or a new sub-list.
    let sub: { node: PMNode; pos: number } | null = null;
    prev.node.forEach((child, offset) => {
      if (!sub && isList(child)) sub = { node: child, pos: prev.pos + 1 + offset };
    });
    const found = sub as { node: PMNode; pos: number } | null;
    if (found) {
      return found.node.canReplaceWith(0, 0, item.type) ? { pos: found.pos + 1, wrap: null } : null;
    }
    const end = prev.node.childCount;
    if (!prev.node.canReplaceWith(end, end, sourceList)) return null;
    if (!sourceList.validContent(Fragment.from(item))) return null;
    return { pos: prev.pos + prev.node.nodeSize - 1, wrap: sourceList };
  }
  // Sibling of the item above, or of one of its ancestors: right after that item.
  const anchor = prev.chain[level];
  if (!anchor) return null;
  const parentLevel = level - 1;
  const parentItem = parentLevel >= 0 ? prev.chain[parentLevel] : null;
  const list = listAround(anchor.pos, parentItem, root);
  if (!list) return null;
  const index = indexIn(list, anchor.pos) + 1;
  return list.node.canReplaceWith(index, index, item.type)
    ? { pos: anchor.pos + anchor.node.nodeSize, wrap: null }
    : null;
}

/** The list holding the item at `itemPos`: the root, or a sub-list of `parentItem`. */
function listAround(
  itemPos: number,
  parentItem: { node: PMNode; pos: number } | null | undefined,
  root: { node: PMNode; pos: number },
): { node: PMNode; pos: number } | null {
  if (!parentItem) return root;
  let found: { node: PMNode; pos: number } | null = null;
  parentItem.node.forEach((child, offset) => {
    const pos = parentItem.pos + 1 + offset;
    if (isList(child) && itemPos > pos && itemPos < pos + child.nodeSize)
      found = { node: child, pos };
  });
  return found;
}

function indexIn(list: { node: PMNode; pos: number }, itemPos: number): number {
  let index = -1;
  list.node.forEach((_child, offset, i) => {
    if (list.pos + 1 + offset === itemPos) index = i;
  });
  return index;
}

/**
 * Move the dragged item (`from`–`to` in `tr.doc`) to `place`, computed on the same document.
 * Returns false when it would land in its own place.
 */
export function moveListItem(
  tr: Transaction,
  from: number,
  to: number,
  item: PMNode,
  place: ListPlace,
): boolean {
  if (!place.wrap && (place.pos === from || place.pos === to)) return false;
  // The only item of a sub-list: remove the sub-list too, or an empty item would take its place.
  const $from = tr.doc.resolve(from);
  if ($from.parent.childCount === 1 && $from.depth > 0) tr.delete($from.before(), $from.after());
  else tr.delete(from, to);
  const at = tr.mapping.map(place.pos);
  if (place.wrap) {
    tr.insert(at, place.wrap.create(null, item));
    tr.setSelection(NodeSelection.create(tr.doc, at + 1));
  } else {
    tr.insert(at, item);
    tr.setSelection(NodeSelection.create(tr.doc, at));
  }
  return true;
}

// --- Geometry ------------------------------------------------------------------

/** Default indentation of a sub-list, when no item shows it. */
const STEP = 24;

interface DropTarget {
  place: ListPlace;
  left: number;
  top: number;
  width: number;
}

interface DragStart {
  /** Pointer x minus the left of the dragged item's text, at the start of the drag. */
  grab: number;
}

function rectOf(view: EditorView, pos: number): DOMRect | null {
  const dom = view.nodeDOM(pos);
  return dom instanceof HTMLElement ? dom.getBoundingClientRect() : null;
}

/** Left of the text of an item at each level, measured on the lines, extrapolated otherwise. */
function levelLefts(view: EditorView, lines: readonly ListLine[], upTo: number): number[] {
  const measured = new Map<number, number>();
  for (const line of lines) {
    if (measured.has(line.level)) continue;
    const r = rectOf(view, line.pos + 1);
    if (r) measured.set(line.level, r.left);
  }
  const base = measured.get(0) ?? 0;
  let step = STEP;
  for (const [level, left] of measured) if (level > 0) step = (left - base) / level;
  const lefts: number[] = [];
  for (let level = 0; level <= upTo; level++)
    lefts.push(measured.get(level) ?? base + level * step);
  return lefts;
}

function dropTarget(
  view: EditorView,
  x: number,
  y: number,
  item: PMNode,
  start: DragStart,
): DropTarget | null {
  const { selection, doc } = view.state;
  if (!(selection instanceof NodeSelection) || !selection.node.eq(item)) return null;
  // The pointer may be in the left margin (outdenting): look for the item at the same height.
  const dom = view.dom.getBoundingClientRect();
  const hit = view.posAtCoords({
    left: Math.min(Math.max(x, dom.left + 2), dom.right - 2),
    top: y,
  });
  if (!hit) return null;
  const root = listRootAt(doc, hit.pos);
  if (!root) return null;
  const lines = listLines(root, [selection.from, selection.to]);
  const sourceList = doc.resolve(selection.from).parent.type;
  // Gap: number of lines whose first line is above the pointer.
  let gap = 0;
  for (const line of lines) {
    const r = rectOf(view, line.pos + 1);
    if (r && y > r.top + r.height / 2) gap++;
  }
  const [min, max] = levelRange(lines, gap);
  const lefts = levelLefts(view, lines, max);
  const textX = x - start.grab;
  const levels: number[] = [];
  for (let level = min; level <= max; level++) levels.push(level);
  levels.sort((a, b) => Math.abs(textX - (lefts[a] ?? 0)) - Math.abs(textX - (lefts[b] ?? 0)));
  for (const level of levels) {
    const place = listPlace(lines, gap, level, item, sourceList, root);
    if (!place) continue;
    const rootRect = rectOf(view, root.pos);
    const next = lines[gap];
    const nextRect = next ? rectOf(view, next.pos) : null;
    const top = nextRect ? nextRect.top : (rootRect?.bottom ?? y);
    const left = lefts[level] ?? 0;
    return { place, left, top, width: Math.max(40, (rootRect?.right ?? left + 200) - left) };
  }
  return null;
}

const DRAGGING_CLASS = "trameo-list-dragging";

/** How far left of the editor a drop still counts (outdenting from the margin). */
const MARGIN = 160;

export const ListItemDrop = Extension.create({
  name: "trameoListItemDrop",
  addProseMirrorPlugins() {
    let line: HTMLElement | null = null;
    let startX: number | null = null;
    let start: DragStart | null = null;

    const hide = () => {
      if (line) line.hidden = true;
      document.body.classList.remove(DRAGGING_CLASS);
    };
    const reset = () => {
      hide();
      startX = null;
      start = null;
    };
    // The drag starts on the block handle, outside the editor: listen on the document.
    const onDragStart = (event: DragEvent) => {
      startX = event.clientX;
      start = null;
    };

    /** How far from the text of the dragged item the pointer grabbed it. */
    const dragStart = (view: EditorView): DragStart => {
      if (start) return start;
      const { selection } = view.state;
      const r = selection instanceof NodeSelection ? rectOf(view, selection.from + 1) : null;
      start = { grab: startX !== null && r ? startX - r.left : -40 };
      return start;
    };

    const targetOf = (view: EditorView, event: DragEvent): DropTarget | null => {
      const item = draggedListItem(view.dragging?.slice);
      if (!item || !view.editable) return null;
      return dropTarget(view, event.clientX, event.clientY, item, dragStart(view));
    };

    const show = (target: DropTarget | null) => {
      const container = line?.parentElement;
      if (!target || !line || !container) return hide();
      const box = container.getBoundingClientRect();
      Object.assign(line.style, {
        left: `${target.left - box.left}px`,
        top: `${target.top - box.top - 1}px`,
        width: `${target.width}px`,
      });
      line.hidden = false;
      // ProseMirror's own drop cursor would show another place.
      document.body.classList.add(DRAGGING_CLASS);
    };

    const drop = (view: EditorView, target: DropTarget) => {
      const item = draggedListItem(view.dragging?.slice);
      reset();
      view.dragging = null;
      const { selection } = view.state;
      if (!item || !(selection instanceof NodeSelection)) return;
      const tr = view.state.tr;
      if (moveListItem(tr, selection.from, selection.to, item, target.place)) {
        view.dispatch(tr.scrollIntoView());
      }
      view.focus();
    };

    /** The pointer is in the left margin of the editor, outside its DOM. */
    const inMargin = (view: EditorView, event: DragEvent): boolean => {
      if (event.target instanceof Node && view.dom.contains(event.target)) return false;
      const box = view.dom.getBoundingClientRect();
      return (
        event.clientX >= box.left - MARGIN &&
        event.clientX < box.left &&
        event.clientY >= box.top &&
        event.clientY <= box.bottom
      );
    };

    return [
      new Plugin({
        key: new PluginKey("trameoListItemDrop"),
        view: (view) => {
          const container =
            (view.dom.closest(".trameo-editor") as HTMLElement | null) ?? view.dom.parentElement;
          line = document.createElement("div");
          line.className = "trameo-list-drop";
          line.hidden = true;
          container?.append(line);
          // Outside the editor DOM, ProseMirror sees nothing: handle the margin here.
          const onMarginOver = (event: DragEvent) => {
            if (!inMargin(view, event)) return;
            const target = targetOf(view, event);
            if (!target) return hide();
            event.preventDefault();
            show(target);
          };
          const onMarginDrop = (event: DragEvent) => {
            if (!inMargin(view, event)) return;
            const target = targetOf(view, event);
            if (!target) return;
            event.preventDefault();
            drop(view, target);
          };
          document.addEventListener("dragstart", onDragStart, true);
          document.addEventListener("dragend", reset, true);
          document.addEventListener("dragover", onMarginOver);
          document.addEventListener("drop", onMarginDrop);
          return {
            destroy: () => {
              document.removeEventListener("dragstart", onDragStart, true);
              document.removeEventListener("dragend", reset, true);
              document.removeEventListener("dragover", onMarginOver);
              document.removeEventListener("drop", onMarginDrop);
              line?.remove();
              line = null;
              document.body.classList.remove(DRAGGING_CLASS);
            },
          };
        },
        props: {
          handleDOMEvents: {
            dragover: (view, event) => {
              show(targetOf(view, event));
              return false;
            },
            dragleave: (view, event) => {
              const next = event.relatedTarget;
              if (!(next instanceof Node) || !view.dom.contains(next)) hide();
              return false;
            },
          },
          handleDrop: (view, event, _slice, moved) => {
            const target = moved ? targetOf(view, event) : null;
            if (!target) {
              reset();
              return false;
            }
            event.preventDefault();
            drop(view, target);
            return true;
          },
        },
      }),
    ];
  },
});
