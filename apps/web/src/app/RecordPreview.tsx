/**
 * Preview of a row's page under its record (#71): the content of the page, read only.
 * Shown only when the page has content. Databases inside the page are not drawn, so that
 * a page showing its own database does not show the record again.
 */
import { CONTENT_FIELD, type FileHost, PageEditor } from "@trameo/editor";
import { useMemo, useSyncExternalStore } from "react";
import type * as Y from "yjs";
import { registry } from "../modules.ts";
import { useDateHost } from "./dates.ts";
import { t } from "./i18n.ts";
import { usePageHost } from "./pagelinks.ts";
import { usePeopleHost } from "./people.ts";
import { hasContent } from "./record.ts";
import { useDocument } from "./sync.ts";
import { useSyncedHost } from "./synced.tsx";

function useHasContent(doc: Y.Doc | null): boolean {
  const store = useMemo(() => {
    const fragment = doc?.getXmlFragment(CONTENT_FIELD) ?? null;
    return {
      subscribe(onChange: () => void) {
        if (!fragment) return () => {};
        fragment.observeDeep(onChange);
        return () => fragment.unobserveDeep(onChange);
      },
      get: () => (fragment ? hasContent(fragment) : false),
    };
  }, [doc]);
  return useSyncExternalStore(store.subscribe, store.get);
}

export function RecordPreview({ rowId, files }: { rowId: string; files: FileHost | null }) {
  const page = useDocument(rowId);
  const doc = page.document && page.loaded && page.denied !== "read" ? page.document.doc : null;
  const filled = useHasContent(doc);
  const pages = usePageHost(rowId);
  const people = usePeopleHost();
  const dates = useDateHost();
  const synced = useSyncedHost(false);
  if (!doc || !filled) return null;
  return (
    <section
      aria-label={t("Page preview")}
      data-record-preview
      // No room kept below the content, as a page would (important: the editor styles are
      // outside the Tailwind layers).
      className="max-h-[32rem] overflow-y-auto border-t border-border pt-3 [&_.trameo-prose]:min-h-0!"
    >
      <PageEditor
        doc={doc}
        registry={registry}
        editable={false}
        label={t("Page preview")}
        files={files}
        pages={pages}
        people={people}
        dates={dates}
        databases={null}
        synced={synced}
      />
    </section>
  );
}
