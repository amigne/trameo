/**
 * Other members' cursors and selections in the page (#88). Presence goes through the Yjs
 * awareness of the page's document: the server stamps each state with the account it comes
 * from (`user.id`), the host gives the name.
 */

import { Extension } from "@tiptap/core";
import { yCursorPlugin } from "@tiptap/y-tiptap";

export type PresenceAwareness = Parameters<typeof yCursorPlugin>[0];

export interface PresenceHost {
  /** Awareness of the page's document. */
  readonly awareness: PresenceAwareness;
  /** Name shown for an account. */
  name(userId: string): string;
}

// Readable on light and dark backgrounds, with white text on them.
const COLORS = [
  "#d9480f",
  "#2b8a3e",
  "#1971c2",
  "#9c36b5",
  "#c2255c",
  "#0c8599",
  "#5f3dc4",
  "#e67700",
  "#364fc7",
  "#087f5b",
];

/** Colour of an account, the same everywhere (cursor, avatar) and for everyone. */
export function presenceColor(userId: string): string {
  let hash = 0;
  for (const char of userId) hash = (hash * 31 + (char.codePointAt(0) ?? 0)) >>> 0;
  return COLORS[hash % COLORS.length] as string;
}

/** The account of a remote awareness state, if the server stamped one. */
export function presenceUser(state: unknown): string | null {
  if (typeof state !== "object" || state === null) return null;
  const user = (state as { user?: unknown }).user;
  if (typeof user !== "object" || user === null) return null;
  const id = (user as { id?: unknown }).id;
  return typeof id === "string" ? id : null;
}

function cursorElement(name: string, color: string): HTMLElement {
  const cursor = document.createElement("span");
  cursor.className = "trameo-remote-cursor";
  cursor.style.borderColor = color;
  const label = document.createElement("span");
  label.className = "trameo-remote-cursor-label";
  label.style.backgroundColor = color;
  label.textContent = name;
  // Word joiners keep the caret on the line of the text it follows.
  cursor.append("⁠", label, "⁠");
  return cursor;
}

export const RemoteCursors = Extension.create<{ host: PresenceHost | null }>({
  name: "remoteCursors",
  addOptions() {
    return { host: null };
  },
  addProseMirrorPlugins() {
    const host = this.options.host;
    if (!host) return [];
    const userOf = (user: Record<string, unknown>) => (typeof user.id === "string" ? user.id : "");
    return [
      yCursorPlugin(host.awareness, {
        awarenessStateFilter: (own, client, state) =>
          own !== client && presenceUser(state) !== null,
        cursorBuilder: (user) =>
          cursorElement(host.name(userOf(user)), presenceColor(userOf(user))),
        selectionBuilder: (user) => ({
          class: "trameo-remote-selection",
          style: `background-color: ${presenceColor(userOf(user))}33`,
        }),
      }),
    ];
  },
});
