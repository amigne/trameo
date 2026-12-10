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
import { createSynced, isRemovedSynced, isSynced, syncedOf } from "@trameo/workspace";
import { useMemo, useRef, useState } from "react";
import { registry } from "../modules.ts";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { navigateToPage } from "./navigation.ts";
import { useSession } from "./session.tsx";
import { holdDocument, readDocument, useDocument } from "./sync.ts";
import { notify } from "./toasts.tsx";
import { useWorkspace } from "./workspace.tsx";

/** Contents just created here: their editor takes the focus once. */
const fresh = new Set<string>();

function SyncedEmbed({ parent, syncId, editable, ancestors }: SyncedEmbedProps) {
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
