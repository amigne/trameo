/**
 * Who else is on a page (#88): the page announces itself through the awareness of its
 * document, the server says which account each state comes from. Avatars in the header,
 * cursors in the editor (`PresenceHost`).
 */

import { type PresenceHost, presenceColor, presenceUser } from "@trameo/editor";
import type { OpenDocument } from "@trameo/sync";
import { useEffect, useMemo, useRef, useState } from "react";
import { t } from "./i18n.ts";
import { useMembers } from "./people.ts";
import { useUser } from "./session.tsx";

export interface Present {
  readonly id: string;
  readonly name: string;
}

export interface Presence {
  /** The others on the page, once each (an account may have several tabs open). */
  readonly present: readonly Present[];
  /** For the editor's cursors; null without a document. */
  readonly host: PresenceHost | null;
}

/** Presence on a page while the component is mounted. */
export function usePresence(document: OpenDocument | null): Presence {
  const me = useUser().id;
  const members = useMembers();
  const names = useRef(members);
  names.current = members;
  const [ids, setIds] = useState<readonly string[]>([]);

  useEffect(() => {
    if (!document) {
      setIds([]);
      return;
    }
    const { awareness } = document;
    // The server replaces `user` with the account: a state without it is not a presence.
    awareness.setLocalStateField("user", {});
    const read = () => {
      const seen = new Set<string>();
      for (const [client, state] of awareness.getStates()) {
        const id = presenceUser(state);
        if (client !== document.doc.clientID && id && id !== me) seen.add(id);
      }
      setIds((current) => {
        const next = [...seen].sort();
        return next.length === current.length && next.every((id, i) => id === current[i])
          ? current
          : next;
      });
    };
    read();
    awareness.on("change", read);
    return () => {
      awareness.off("change", read);
      const state = awareness.getLocalState();
      if (state && "user" in state) {
        const { user: _, ...rest } = state;
        awareness.setLocalState(rest);
      }
    };
  }, [document, me]);

  const host = useMemo<PresenceHost | null>(
    () =>
      document && {
        awareness: document.awareness,
        name: (id) => names.current.name(id),
      },
    [document],
  );
  const present = useMemo(() => ids.map((id) => ({ id, name: members.name(id) })), [ids, members]);
  return { present, host };
}

const SHOWN = 4;

function initials(name: string): string {
  const words = name
    .trim()
    .split(/[\s@._-]+/u)
    .filter(Boolean);
  const letters = words.length > 1 ? [words[0], words[1]] : [name.trim()];
  return letters
    .map((word) => [...(word ?? "")].slice(0, words.length > 1 ? 1 : 2).join(""))
    .join("")
    .toUpperCase();
}

/** Avatars of the others on the page, in its header. */
export function PresenceAvatars({ present }: { present: readonly Present[] }) {
  if (present.length === 0) return null;
  const names = present.map((p) => p.name).join(", ");
  const label = t("Also on this page: {{names}}", { names });
  const hidden = present.length - SHOWN;
  return (
    <div role="img" aria-label={label} title={label} className="mr-1 flex -space-x-1.5">
      {present.slice(0, hidden > 0 ? SHOWN - 1 : SHOWN).map((person) => (
        <span
          key={person.id}
          aria-hidden
          data-presence={person.id}
          className="flex size-6 items-center justify-center rounded-full font-medium text-[10px] text-white ring-2 ring-bg"
          style={{ backgroundColor: presenceColor(person.id) }}
        >
          {initials(person.name)}
        </span>
      ))}
      {hidden > 0 && (
        <span
          aria-hidden
          className="flex size-6 items-center justify-center rounded-full bg-bg-active font-medium text-[10px] text-fg-muted ring-2 ring-bg"
        >
          +{hidden + 1}
        </span>
      )}
    </div>
  );
}
