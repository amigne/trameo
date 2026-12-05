/**
 * Whiteboards (ADR 0029, #28). A whiteboard is an item of the tree (`kind: "whiteboard"`)
 * whose own Yjs document (id = the item id) holds its elements:
 *
 *   elements: Y.Map<elementId, Y.Map<field, JSON value>>
 *
 * An element is the JSON of an Excalidraw element (type, x, y, width, height, angle,
 * strokeColor, text, points, fileId…), one field per key: two devices changing different
 * elements, or different fields of one element, merge without losing either change. The
 * stacking order is the fractional `index` field. Arrays (the points of a stroke or of an
 * arrow) are replaced whole. A deleted element is removed from the map.
 *
 * This module knows nothing of the drawing library: `WhiteboardSync` binds a document to
 * any scene of elements with an `id`, a `version` and an `isDeleted` flag.
 */
import * as Y from "yjs";
import { type CreatePageOptions, createPage } from "./ops.ts";

export const WHITEBOARD_KIND = "whiteboard";
export const ELEMENTS = "elements";

/** An element as stored: plain JSON fields. */
export type BoardElement = { readonly id: string } & Readonly<Record<string, unknown>>;

/** An element of the scene shown: the fields the binding relies on. */
export interface SceneElement {
  readonly id: string;
  readonly version: number;
  readonly isDeleted: boolean;
  readonly [field: string]: unknown;
}

/** A new whiteboard in the tree. Its document is created when it opens. */
export function createWhiteboard(
  root: Y.Doc,
  options: Omit<CreatePageOptions, "kind"> = {},
): string {
  return createPage(root, { ...options, kind: WHITEBOARD_KIND });
}

export function elementsOf(doc: Y.Doc): Y.Map<Y.Map<unknown>> {
  return doc.getMap<Y.Map<unknown>>(ELEMENTS);
}

function readElement(id: string, fields: Y.Map<unknown>): BoardElement {
  const out: Record<string, unknown> = {};
  for (const [key, value] of fields) out[key] = value;
  out.id = id;
  return out as BoardElement;
}

/** Stacking order: fractional index (plain string order), then id. */
export function compareElements(a: BoardElement, b: BoardElement): number {
  const ai = typeof a.index === "string" ? a.index : "";
  const bi = typeof b.index === "string" ? b.index : "";
  if (ai !== bi) return ai < bi ? -1 : 1;
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

/** Every element of a whiteboard, bottom first. */
export function readElements(doc: Y.Doc): BoardElement[] {
  const out: BoardElement[] = [];
  for (const [id, fields] of elementsOf(doc)) {
    if (fields instanceof Y.Map) out.push(readElement(id, fields));
  }
  return out.sort(compareElements);
}

function same(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Writes the fields of an element that differ from the stored ones. */
function writeElement(map: Y.Map<Y.Map<unknown>>, element: SceneElement): void {
  let fields = map.get(element.id);
  if (!(fields instanceof Y.Map)) {
    fields = new Y.Map<unknown>();
    map.set(element.id, fields);
  }
  for (const [key, value] of Object.entries(element)) {
    // Yjs cannot store `undefined`; the id is the key of the entry.
    if (value === undefined || key === "id" || key === "isDeleted") continue;
    if (!same(fields.get(key), value)) fields.set(key, value);
  }
}

/**
 * Writes elements into a whiteboard document (all their fields), and removes the deleted
 * ones. Used by the import and the tests; the editor goes through `WhiteboardSync`.
 */
export function writeElements(doc: Y.Doc, elements: readonly SceneElement[]): void {
  const map = elementsOf(doc);
  doc.transact(() => {
    for (const element of elements) {
      if (element.isDeleted) map.delete(element.id);
      else writeElement(map, element);
    }
  });
}

/** Elements changed on another device (or by an import): to put into the scene. */
export interface RemoteChange {
  readonly changed: readonly BoardElement[];
  readonly removed: readonly string[];
}

/**
 * Binds a whiteboard document to a scene. The scene reports its elements after each
 * change (`push`): only those whose version moved are written. Changes made elsewhere
 * come back through `observe`, and are not written back.
 */
export class WhiteboardSync {
  readonly #doc: Y.Doc;
  readonly #map: Y.Map<Y.Map<unknown>>;
  /** Version of each element as last written or read. */
  readonly #known = new Map<string, number>();

  constructor(doc: Y.Doc) {
    this.#doc = doc;
    this.#map = elementsOf(doc);
  }

  /** The elements to show first. */
  initial(): BoardElement[] {
    const elements = readElements(this.#doc);
    for (const element of elements) this.#remember(element);
    return elements;
  }

  #remember(element: BoardElement): void {
    this.#known.set(element.id, typeof element.version === "number" ? element.version : 0);
  }

  /** Writes the elements of the scene that changed since the last call. True if any. */
  push(elements: readonly SceneElement[]): boolean {
    const todo = elements.filter((element) => {
      if (element.isDeleted) return this.#map.has(element.id);
      return this.#known.get(element.id) !== element.version || !this.#map.has(element.id);
    });
    if (todo.length === 0) return false;
    this.#doc.transact(() => {
      for (const element of todo) {
        this.#known.set(element.id, element.version);
        if (element.isDeleted) this.#map.delete(element.id);
        else writeElement(this.#map, element);
      }
    }, this);
    return true;
  }

  /** Calls `listener` with the changes made by others. Returns the unsubscribe. */
  observe(listener: (change: RemoteChange) => void): () => void {
    const handler = (events: Y.YEvent<Y.AbstractType<unknown>>[], tr: Y.Transaction) => {
      if (tr.origin === this) return;
      const ids = new Set<string>();
      for (const event of events) {
        if (event.target === this.#map) {
          for (const key of (event as Y.YMapEvent<unknown>).keysChanged) ids.add(key);
        } else {
          const first = event.path[0];
          if (typeof first === "string") ids.add(first);
        }
      }
      const changed: BoardElement[] = [];
      const removed: string[] = [];
      for (const id of ids) {
        const fields = this.#map.get(id);
        if (fields instanceof Y.Map) {
          const element = readElement(id, fields);
          this.#remember(element);
          changed.push(element);
        } else {
          this.#known.delete(id);
          removed.push(id);
        }
      }
      if (changed.length > 0 || removed.length > 0) {
        listener({ changed: changed.sort(compareElements), removed });
      }
    };
    this.#map.observeDeep(handler);
    return () => this.#map.unobserveDeep(handler);
  }
}

/**
 * Merges a remote change into the elements of a scene: changed elements replace theirs
 * (or are added), removed ones go, and the result is in stacking order.
 */
export function mergeRemote<T extends { readonly id: string; readonly index?: unknown }>(
  scene: readonly T[],
  change: RemoteChange,
  restore: (elements: readonly BoardElement[]) => readonly T[],
): T[] {
  const removed = new Set(change.removed);
  const byId = new Map<string, T>();
  for (const element of scene) if (!removed.has(element.id)) byId.set(element.id, element);
  for (const element of restore(change.changed)) byId.set(element.id, element);
  return [...byId.values()].sort((a, b) =>
    compareElements(a as unknown as BoardElement, b as unknown as BoardElement),
  );
}

/** Ids of the attached files the images of a whiteboard show (ADR 0008). */
export function whiteboardFileIds(doc: Y.Doc): Set<string> {
  const found = new Set<string>();
  for (const fields of elementsOf(doc).values()) {
    if (!(fields instanceof Y.Map)) continue;
    const fileId = fields.get("fileId");
    if (fields.get("type") === "image" && typeof fileId === "string") found.add(fileId);
  }
  return found;
}

/** Texts of a whiteboard, bottom first: frame names, then texts (shapes, notes, labels). */
export function whiteboardTexts(doc: Y.Doc): string[] {
  const out: string[] = [];
  for (const element of readElements(doc)) {
    const text =
      element.type === "text"
        ? (element.originalText ?? element.text)
        : element.type === "frame"
          ? element.name
          : null;
    if (typeof text === "string" && text.trim()) out.push(text.trim());
  }
  return out;
}
