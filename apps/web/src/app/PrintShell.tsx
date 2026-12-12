/**
 * Printable page for the PDF made by the server (#2, ADR 0038): `/print/<page id>`, opened
 * by the rendering service with a print ticket. It shows the page as the browser prints it
 * (print style sheet, light theme, footnotes at the end), and sets `trameoPrintReady` once
 * the content, its images and the fonts are there.
 */
import { useQuery } from "@tanstack/react-query";
import { getSchema } from "@tiptap/core";
import { prosemirrorJSONToYXmlFragment } from "@tiptap/y-tiptap";
import {
  CONTENT_FIELD,
  type Editor,
  type FileHost,
  IconFilesProvider,
  IconGlyph,
  type JSONContent,
  PageEditor,
  type PageHost,
} from "@trameo/editor";
import { useEffect, useMemo, useState } from "react";
import * as Y from "yjs";
import { registry } from "../modules.ts";
import { api } from "./api.ts";
import { useApplyFormats } from "./formats.ts";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { PrintNotes } from "./print.tsx";
import { applyTheme } from "./theme.ts";

declare global {
  interface Window {
    trameoPrintReady?: boolean;
  }
}

const PRINT_PATH = /^\/print\/([0-9a-f-]{36})\/?$/;

/** The page to print, when the address is the printable page. */
export function printedPage(pathname: string): string | null {
  return PRINT_PATH.exec(pathname)?.[1] ?? null;
}

const NO_OP = () => {};
// The same object at every call: blocks read it as an external store.
const REMOTE = { state: "remote" } as const;

/** Files as stored on the server: nothing to upload, nothing pending. */
const files: FileHost = {
  canUpload: false,
  maxSize: null,
  add: () => {
    throw new Error("read-only");
  },
  url: (fileId, options) => `/api/v1/files/${fileId}${options?.download ? "?download=true" : ""}`,
  status: () => REMOTE,
  subscribe: () => NO_OP,
  retry: NO_OP,
  report: NO_OP,
};

function pageHost(titles: Record<string, string>): PageHost {
  // One reference per page: blocks read it as an external store.
  const refs = new Map(Object.entries(titles).map(([id, title]) => [id, { id, title }]));
  return {
    search: () => [],
    get: (id) => refs.get(id) ?? null,
    subscribe: () => NO_OP,
    open: NO_OP,
  };
}

/** Resolves once every image of the page is loaded (or failed) and the fonts are ready. */
async function settled(): Promise<void> {
  await document.fonts.ready;
  const images = [...document.images].filter((image) => !image.complete);
  await Promise.all(
    images.map(
      (image) =>
        new Promise<void>((resolve) => {
          image.addEventListener("load", () => resolve(), { once: true });
          image.addEventListener("error", () => resolve(), { once: true });
        }),
    ),
  );
}

export function PrintShell({ pageId }: { pageId: string }) {
  const session = useQuery({
    queryKey: ["session"],
    queryFn: async () => (await api.GET("/api/v1/auth/session")).data ?? null,
  });
  useApplyFormats(session.data?.user?.preferences ?? null);
  const content = useQuery({
    queryKey: ["print", pageId],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/pages/{page_id}/print-content", {
        params: { path: { page_id: pageId } },
      });
      if (error || !data) throw new Error("page unavailable");
      return data;
    },
    retry: false,
  });
  const doc = useMemo(() => {
    if (!content.data) return null;
    const next = new Y.Doc();
    const schema = getSchema([...registry.extensions]);
    prosemirrorJSONToYXmlFragment(
      schema,
      content.data.content as JSONContent,
      next.getXmlFragment(CONTENT_FIELD),
    );
    return next;
  }, [content.data]);
  useEffect(() => () => doc?.destroy(), [doc]);
  const pages = useMemo(() => pageHost(content.data?.titles ?? {}), [content.data]);
  const [editor, setEditor] = useState<Editor | null>(null);

  useEffect(() => applyTheme("light"), []);
  useEffect(() => {
    if (content.data) document.title = pageLabel(content.data.title);
  }, [content.data]);
  useEffect(() => {
    if (!editor && !content.isError) return;
    let cancelled = false;
    // One frame for the blocks to draw, then wait for their images.
    requestAnimationFrame(() => {
      void settled().then(() => {
        if (!cancelled) window.trameoPrintReady = true;
      });
    });
    return () => {
      cancelled = true;
    };
  }, [editor, content.isError]);

  if (content.isError) {
    return <p className="p-8 text-danger">{t("Page not found")}</p>;
  }
  if (!content.data || !doc) return null;
  return (
    <IconFilesProvider value={files}>
      <main className="trameo-print-page mx-auto w-full max-w-[820px] px-6 py-10">
        {content.data.icon && (
          <p className="mb-2 text-[40px] leading-none" aria-hidden>
            <IconGlyph icon={content.data.icon} size={44} strokeWidth={1.5} />
          </p>
        )}
        <h1 className="mb-4 text-[32px] font-bold tracking-tight">
          {pageLabel(content.data.title)}
        </h1>
        <PageEditor
          doc={doc}
          registry={registry}
          editable={false}
          files={files}
          pages={pages}
          onEditor={setEditor}
        />
        <PrintNotes editor={editor} />
      </main>
    </IconFilesProvider>
  );
}
