/**
 * People mentions: the editor receives a `PeopleHost` that knows the members of the
 * workspace. Blocks read it from the editor's storage, like the `PageHost`.
 */
import { type Editor, Extension } from "@tiptap/core";
import { useSyncExternalStore } from "react";

export interface PersonRef {
  readonly id: string;
  /** Shown name. */
  readonly name: string;
}

export interface PeopleHost {
  /** Members whose name matches, the most relevant first. */
  search(query: string, limit?: number): readonly PersonRef[];
  /** Member of the workspace, or null if they are not (or no longer) part of it. */
  get(id: string): PersonRef | null;
  /** True once the list of members is loaded (before, "missing" means nothing). */
  ready(): boolean;
  /** Notifies when the list of members changes. */
  subscribe(listener: () => void): () => void;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoPeople: { host: PeopleHost | null };
  }
}

export const PeopleSupport = Extension.create<{ host: PeopleHost | null }>({
  name: "trameoPeople",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function peopleHostOf(editor: Editor): PeopleHost | null {
  return editor.storage.trameoPeople?.host ?? null;
}

const noop = () => {};

export type PersonState =
  | { status: "unknown" }
  | { status: "member"; person: PersonRef }
  | { status: "absent" };

/** Mentioned person, updated when they are renamed or leave the workspace. */
export function usePerson(editor: Editor, userId: string | null): PersonState {
  const host = peopleHostOf(editor);
  const key = useSyncExternalStore(
    (listener) => host?.subscribe(listener) ?? noop,
    () => {
      if (!host || !userId || !host.ready()) return "?";
      const person = host.get(userId);
      return person ? `=${person.name}` : "-";
    },
  );
  if (key === "?") return { status: "unknown" };
  if (key === "-") return { status: "absent" };
  return { status: "member", person: { id: userId as string, name: key.slice(1) } };
}
