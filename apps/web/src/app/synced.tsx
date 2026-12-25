/**
 * Synced blocks (ADR 0028): the application side of `SyncedHost`. A synced block shows an
 * editor of its content document, with the hosts of the page it is in; a synced block
 * inside it receives the ids of the contents around it, so that a content shown inside
 * itself is not drawn again.
 */
import type { JSONContent } from "@tiptap/core";
import { prosemirrorJSONToYXmlFragment, yXmlFragmentToProsemirrorJSON } from "@tiptap/y-tiptap";
import {
  CONTENT_FIELD,
  databaseHostOf,
  dateHostOf,
  fileHostOf,
  PageEditor,
  pageHostOf,
  peopleHostOf,
  type SyncedEmbedProps,
  type SyncedHost,
  type SyncedLocation,
  syncedHostOf,
  templateHostOf,
} from "@trameo/editor";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { createSynced, isRemovedSynced, isSynced, syncedOf } from "@trameo/workspace";
import { useEffect, useMemo, useRef, useState } from "react";
import { registry } from "../modules.ts";
import { api } from "./api.ts";
import { formatWhen } from "./comments.tsx";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { navigateToPage } from "./navigation.ts";
import { useMembers } from "./people.ts";
import { useSession } from "./session.tsx";
import { holdDocument, readDocument, useDocument } from "./sync.ts";
import { notify } from "./toasts.tsx";
import { useWorkspace } from "./workspace.tsx";

/** Who last changed a synced content, and when (ADR 0022, #36): its own stamp. */
function SyncedStamp({ syncId }: { syncId: string }) {
  const { doc: root } = useWorkspace();
  const members = useMembers();
  const [stamp, setStamp] = useState<{ at: number; by: string } | null>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!root) return;
    const contents = syncedOf(root);
    const read = () => {
      const entry = contents.get(syncId);
      const at = entry?.get("editedAt");
      const by = entry?.get("editedBy");
      setStamp(typeof at === "number" && typeof by === "string" ? { at, by } : null);
      setNow(Date.now());
    };
    read();
    contents.observeDeep(read);
    // "5 minutes ago" moves on by itself.
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => {
      contents.unobserveDeep(read);
      window.clearInterval(timer);
    };
  }, [root, syncId]);
  if (!stamp) return null;
  const exact = dateTimeFormat(currentFormats(), { dateStyle: "long", timeStyle: "short" }).format(
    stamp.at,
  );
  return (
    <p className="trameo-synced-stamp" title={exact}>
      {t("Edited by {{name}}, {{when}}", {
        name: members.name(stamp.by),
        when: formatWhen(stamp.at, now),
      })}
    </p>
  );
}

/** Synced contents inside others: how deep, like the server, and how many at once in a page. */
const MAX_DEPTH = 8;
const MAX_NESTED = 60;

/** Whether a content inside another is drawn: each is an editor, and a page shows a limited
 * number of them. */
function useNestedPlace(host: SyncedHost | null, depth: number): "open" | "waiting" | "full" {
  const [place, setPlace] = useState<"open" | "waiting" | "full">(depth === 0 ? "open" : "waiting");
  const nested = host?.nested;
  useEffect(() => {
    if (depth === 0) return;
    if (!nested || depth >= MAX_DEPTH || nested.count >= MAX_NESTED) {
      setPlace("full");
      return;
    }
    nested.count += 1;
    setPlace("open");
    return () => {
      nested.count -= 1;
    };
  }, [nested, depth]);
  return place;
}

function SyncedEmbed(props: SyncedEmbedProps) {
  const place = useNestedPlace(syncedHostOf(props.parent), props.ancestors.length);
  if (place === "full") {
    return (
      <p className="trameo-synced-missing">
        {t("Not shown here: too many synced blocks are inside each other.")}
      </p>
    );
  }
  return place === "open" ? <SyncedContent {...props} /> : null;
}

/** Contents just created here: their editor takes the focus once. */
const fresh = new Set<string>();

function SyncedContent({ parent, syncId, editable, ancestors }: SyncedEmbedProps) {
  const opened = useDocument(syncId);
  const [autofocus] = useState(() => fresh.delete(syncId));
  const host = syncedHostOf(parent);
  const nested = useMemo<SyncedHost | null>(
    () => (host ? { ...host, ancestors: [...ancestors, syncId] } : null),
    [host, ancestors, syncId],
  );
  if (opened.denied === "read") {
    return <p className="trameo-synced-missing">{t("You do not have access to this content.")}</p>;
  }
  if (!opened.document || !opened.loaded) {
    return <p className="trameo-synced-note">{t("Loading…")}</p>;
  }
  return (
    <>
      <PageEditor
        doc={opened.document.doc}
        registry={registry}
        editable={editable && opened.denied === null}
        autofocus={autofocus && editable}
        label={t("Synced block content")}
        files={fileHostOf(parent)}
        pages={pageHostOf(parent)}
        people={peopleHostOf(parent)}
        dates={dateHostOf(parent)}
        databases={databaseHostOf(parent)}
        templates={templateHostOf(parent)}
        synced={nested}
      />
      {/* Shown on hover or selection, only where the block can be edited (#36). */}
      {editable && <SyncedStamp syncId={syncId} />}
    </>
  );
}

/** The synced contents of the workspace, for the editor of a page. */
export function useSyncedHost(canCreate: boolean): SyncedHost | null {
  const { doc: root, tree } = useWorkspace();
  const { state } = useSession();
  const userId = state.kind === "user" ? state.user.id : null;
  const current = useRef(tree);
  current.current = tree;
  const create = useRef(canCreate);
  create.current = canCreate;
  return useMemo<SyncedHost | null>(() => {
    if (!root) return null;
    return {
      Embed: SyncedEmbed,
      ancestors: [],
      nested: { count: 0 },
      create() {
        if (!create.current) return null;
        const id = createSynced(root, userId);
        fresh.add(id);
        return id;
      },
      async createFrom(blocks, schema) {
        if (!create.current) return null;
        const id = createSynced(root, userId);
        try {
          const held = await holdDocument(id);
          try {
            held.doc.transact(() => {
              prosemirrorJSONToYXmlFragment(
                schema,
                { type: "doc", content: blocks },
                held.doc.getXmlFragment(CONTENT_FIELD),
              );
            });
          } finally {
            held.release();
          }
          return id;
        } catch {
          // Nothing shows it: the entry goes, the blocks stay in the page.
          syncedOf(root).delete(id);
          notify(t("The synced block could not be created."), "error");
          return null;
        }
      },
      known: (syncId) => isSynced(root, syncId),
      removed: (syncId) => isRemovedSynced(root, syncId),
      async locations(syncId) {
        const { data, error } = await api.GET("/api/v1/pages/{sync_id}/synced-locations", {
          params: { path: { sync_id: syncId } },
        });
        if (error || !data) throw new Error("locations unavailable");
        return data.flatMap((item): SyncedLocation[] => {
          const record = current.current.get(item.page_id);
          if (!record) return [];
          return [
            {
              pageId: item.page_id,
              title: pageLabel(record.title),
              icon: record.icon,
              trashed: item.trashed,
            },
          ];
        });
      },
      open: (pageId) => navigateToPage(pageId),
      read: (syncId) =>
        readDocument(syncId, (doc) => {
          const json = yXmlFragmentToProsemirrorJSON(doc.getXmlFragment(CONTENT_FIELD)) as {
            content?: JSONContent[];
          };
          return json.content ?? [];
        }),
    };
  }, [root, userId]);
}
