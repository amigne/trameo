/**
 * Mentions de personnes : l'éditeur reçoit un `PeopleHost` qui connaît les membres de
 * l'espace. Les blocs le lisent dans le stockage de l'éditeur, comme le `PageHost`.
 */
import { type Editor, Extension } from "@tiptap/core";
import { useSyncExternalStore } from "react";

export interface PersonRef {
  readonly id: string;
  /** Nom affiché. */
  readonly name: string;
}

export interface PeopleHost {
  /** Membres dont le nom correspond, les plus pertinents d'abord. */
  search(query: string, limit?: number): readonly PersonRef[];
  /** Membre de l'espace, ou null s'il n'en fait pas (ou plus) partie. */
  get(id: string): PersonRef | null;
  /** Vrai une fois la liste des membres chargée (avant, « absent » ne veut rien dire). */
  ready(): boolean;
  /** Prévient quand la liste des membres change. */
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

/** Personne mentionnée, mise à jour quand elle est renommée ou quitte l'espace. */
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
