/**
 * Containers emptied by a merge (#982).
 *
 * Yjs merges the children of a block, not what its type asks for: when two devices each
 * delete a different item of the same list, the list ends up empty, which the editor cannot
 * show. Such a container gets back the least it needs, an empty line, before the editor
 * reads it. It is never deleted: an item another device added to it, not received yet,
 * would go with it.
 *
 * Every open editor repairs the page on its own. They all write the same blocks under the
 * same identifiers (`repairClient`), which Yjs then keeps once (#998).
 */
import { type Editor, Extension, type JSONContent } from "@tiptap/core";
import { Fragment, type NodeType, type Node as PMNode, type Schema } from "@tiptap/pm/model";
import { prosemirrorToYXmlFragment, ySyncPluginKey } from "@tiptap/y-tiptap";
import * as Y from "yjs";

const REPAIR_ORIGIN = "trameo-repair";

type Container = Y.XmlFragment | Y.XmlElement;

/** The blocks a container has, as far as its type is concerned; null when one is unknown. */
function childrenOf(container: Container, schema: Schema): Fragment | null {
  const children: PMNode[] = [];
  for (const child of container.toArray()) {
    if (child instanceof Y.XmlText) {
      if (child.length > 0) children.push(schema.text("x"));
      continue;
    }
    const type = child instanceof Y.XmlElement ? schema.nodes[child.nodeName] : undefined;
    if (!type) return null;
    try {
      children.push(type.create());
    } catch {
      return null; // an attribute without a default
    }
  }
  return Fragment.from(children);
}

/**
 * Whether a table lost all its cells. The schema accepts rows without cells, which the
 * table then drops. A single row may have none: the merged cells above cover it.
 */
function isBareTable(table: unknown): boolean {
  return (
    table instanceof Y.XmlElement &&
    table.nodeName === "table" &&
    table.toArray().every((row) => row instanceof Y.XmlElement && row.length === 0)
  );
}

/** What a container misses, and where: null when it misses nothing, or cannot be completed. */
function missing(
  type: NodeType,
  children: Fragment,
  schema: Schema,
  parent: unknown,
): { index: number; nodes: Fragment } | null {
  // Only a row without cells makes the whole table be read (#1004).
  if (type === schema.nodes.tableRow && !children.childCount && isBareTable(parent)) {
    const cell = schema.nodes.tableCell?.createAndFill();
    return cell ? { index: 0, nodes: Fragment.from(cell) } : null;
  }
  if (type.validContent(children)) return null;
  const after = type.contentMatch.matchFragment(children)?.fillBefore(Fragment.empty, true);
  let found = after ? { index: children.childCount, nodes: after } : null;
  if (!found) {
    const before = type.contentMatch.fillBefore(children, true);
    if (before) found = { index: 0, nodes: before };
  }
  if (!found?.nodes.childCount) return null;
  const { tableRow, tableCell } = schema.nodes;
  const nodes: PMNode[] = [];
  found.nodes.forEach((node) => {
    const cell = node.type === tableRow && !node.childCount ? tableCell?.createAndFill() : null;
    nodes.push(cell ? node.copy(Fragment.from(cell)) : node);
  });
  return { index: found.index, nodes: Fragment.from(nodes) };
}

function toYjs(node: PMNode): Y.XmlElement {
  const element = new Y.XmlElement(node.type.name);
  for (const [name, value] of Object.entries(node.attrs)) {
    if (value !== null && value !== undefined) element.setAttribute(name, value);
  }
  const children: Y.XmlElement[] = [];
  node.forEach((child) => {
    children.push(toYjs(child));
  });
  element.insert(0, children);
  return element;
}

/**
 * The Yjs client under which a repair is written: the same on every device that sees the same
 * container and adds the same blocks to it, and another as soon as one of them differs. Two
 * different changes under one identifier would make the devices diverge.
 */
function repairClient(container: Container, index: number, nodes: Fragment): number {
  const parts: unknown[] = [];
  const own = container._item;
  parts.push(own ? [own.id.client, own.id.clock] : "root", index, nodes.toJSON());
  // The children, deleted ones included: these are joined differently from device to device.
  let last: { client: number; end: number; deleted: boolean; part: unknown[] } | null = null;
  for (let item = container._start; item; item = item.right) {
    const { client, clock } = item.id;
    if (last && last.client === client && last.end === clock && last.deleted === item.deleted) {
      last.end += item.length;
      last.part[2] = last.end;
      continue;
    }
    const part: unknown[] = [client, clock, clock + item.length, item.deleted];
    parts.push(part);
    last = { client, end: clock + item.length, deleted: item.deleted, part };
  }
  // FNV-1a, on 32 bits as the clients of Yjs.
  let hash = 0x811c9dc5;
  for (const char of new TextEncoder().encode(JSON.stringify(parts))) {
    hash = Math.imul(hash ^ char, 0x01000193);
  }
  return hash >>> 0;
}

/** Completes these containers; returns how many needed it. */
function complete(containers: Iterable<Container>, fragment: Y.XmlFragment, schema: Schema) {
  const pending: { container: Container; index: number; nodes: Fragment; client: number }[] = [];
  for (const container of containers) {
    const root = container === fragment;
    // An empty page is a new page, which the editor fills itself.
    if (root && container.length === 0) continue;
    const type = root ? schema.topNodeType : schema.nodes[(container as Y.XmlElement).nodeName];
    const children = type && !type.isLeaf ? childrenOf(container, schema) : null;
    const found = type && children ? missing(type, children, schema, container.parent) : null;
    if (found) {
      const client = repairClient(container, found.index, found.nodes);
      pending.push({ container, ...found, client });
    }
  }
  if (pending.length === 0) return 0;
  const { doc } = fragment;
  const apply = () => {
    for (const { container, index, nodes, client } of pending) {
      const added: Y.XmlElement[] = [];
      nodes.forEach((node) => {
        added.push(toYjs(node));
      });
      // `index` counts the texts that hold something: at the start or at the end.
      const at = index === 0 ? 0 : container.length;
      // A client already there (another repair, or by chance another device) is not reused.
      if (!doc || doc.store.clients.has(client)) {
        container.insert(at, added);
        continue;
      }
      const own = doc.clientID;
      doc.clientID = client;
      try {
        container.insert(at, added);
      } finally {
        doc.clientID = own;
      }
    }
  };
  if (doc) doc.transact(apply, REPAIR_ORIGIN);
  else apply();
  return pending.length;
}

/** Completes the containers of a page that miss a block they need; returns how many. */
export function repairFragment(fragment: Y.XmlFragment, schema: Schema): number {
  const all: Container[] = [];
  const walk = (container: Container) => {
    all.push(container);
    for (const child of container.toArray()) if (child instanceof Y.XmlElement) walk(child);
  };
  walk(fragment);
  return complete(all, fragment, schema);
}

/** The containers of the page whose children a transaction changed. */
function changedContainers(transaction: Y.Transaction, fragment: Y.XmlFragment): Container[] {
  const found: Container[] = [];
  for (const [type, keys] of transaction.changed as Map<unknown, Set<string | null>>) {
    if (!(type instanceof Y.XmlFragment) || !keys.has(null)) continue;
    let top: unknown = type;
    let deleted = false;
    while (top instanceof Y.XmlElement && top.parent) {
      deleted ||= top._item?.deleted === true;
      top = top.parent;
    }
    if (top === fragment && !deleted) found.push(type);
  }
  return found;
}

/**
 * Repairs the page when it opens, then after each change that comes from elsewhere, before
 * the editor sees it. Only where the person can write: the change goes to the others.
 */
export const ContentRepair = Extension.create<
  { fragment: Y.XmlFragment | null },
  { stop: (() => void) | null }
>({
  name: "trameoContentRepair",
  addOptions: () => ({ fragment: null }),
  addStorage: () => ({ stop: null }),
  onBeforeCreate() {
    const { fragment } = this.options;
    const { editor } = this;
    const doc = fragment?.doc;
    if (!fragment || !doc) return;
    if (editor.options.editable) repairFragment(fragment, editor.schema);
    const check = (transaction: Y.Transaction) => {
      // What is typed in an editor is valid already.
      if (transaction.origin === ySyncPluginKey || transaction.origin === REPAIR_ORIGIN) return;
      if (!editor.options.editable) return;
      complete(changedContainers(transaction, fragment), fragment, editor.schema);
    };
    doc.on("beforeObserverCalls", check);
    this.storage.stop = () => doc.off("beforeObserverCalls", check);
  },
  onDestroy() {
    this.storage.stop?.();
    this.storage.stop = null;
  },
});

/** Whether the editor hides content of the page that it cannot show. */
export function hidesContent(editor: Editor): boolean {
  return Boolean(ySyncPluginKey.getState(editor.state)?.binding?.invalidContentError);
}

/** Puts back the content of a version, even over content the editor cannot show. */
export function restoreContent(editor: Editor, content: JSONContent): void {
  if (JSON.stringify(editor.getJSON()) === JSON.stringify(content) && !hidesContent(editor)) return;
  const fragment = ySyncPluginKey.getState(editor.state)?.type as Y.XmlFragment;
  // Before touching the page: throws on a block this editor does not know.
  const node = editor.schema.nodeFromJSON(content);
  if (!hidesContent(editor)) {
    editor.commands.setContent(node, { emitUpdate: true });
    // The version may have been saved while it missed something.
    repairFragment(fragment, editor.schema);
    return;
  }
  // The editor refuses every change meanwhile: written in the shared document instead.
  fragment.doc?.transact(() => {
    fragment.delete(0, fragment.length);
    prosemirrorToYXmlFragment(node, fragment);
  }, REPAIR_ORIGIN);
  repairFragment(fragment, editor.schema);
}
