/**
 * The canvas of a whiteboard (ADR 0029): Excalidraw bound to the whiteboard document.
 * Loaded on demand (it weighs more than the rest of the application).
 *
 * - Local changes are written to the document a few times per second, only for the
 *   elements whose version moved (`WhiteboardSync`); changes from other devices are put
 *   into the scene without entering the local undo history.
 * - Images are attached files (ADR 0008): the file id is the image's `fileId`, so they
 *   are kept offline and uploaded like the files of pages.
 * - Fonts are served by Trameo (`/excalidraw/`), never by a CDN.
 */
import {
  CaptureUpdateAction,
  convertToExcalidrawElements,
  Excalidraw,
  exportToBlob,
  exportToSvg,
  MainMenu,
  restoreElements,
} from "@excalidraw/excalidraw";
import "@excalidraw/excalidraw/index.css";
import type {
  ExcalidrawElement,
  FileId,
  OrderedExcalidrawElement,
} from "@excalidraw/excalidraw/element/types";
import type {
  BinaryFileData,
  DataURL,
  ExcalidrawImperativeAPI,
} from "@excalidraw/excalidraw/types";
import { currentLocale } from "@trameo/i18n";
import {
  type BoardElement,
  mergeRemote,
  type SceneElement,
  WhiteboardSync,
} from "@trameo/workspace";
import { FileText, StickyNote } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { t } from "../i18n.ts";
import { navigateToPage } from "../navigation.ts";
import type { WhiteboardCanvasProps } from "./types.ts";

/** How often local changes are written (ms). */
const WRITE_DELAY = 80;
const PAGE_LINK = /^(?:https?:\/\/[^/]+)?\/p\/([0-9a-f-]{36})\/?(?:[#?].*)?$/;
/** Sticky note colors (fill, border). */
const NOTE_FILL = "#ffec99";
const NOTE_STROKE = "#f08c00";

/** Excalidraw language closest to the interface language. */
function excalidrawLanguage(): string {
  const locale = currentLocale();
  return locale.startsWith("fr") ? "fr-FR" : locale.startsWith("de") ? "de-DE" : "en";
}

function isDark(): boolean {
  const forced = document.documentElement.dataset.theme;
  if (forced) return forced === "dark";
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

function useDarkTheme(): boolean {
  const [dark, setDark] = useState(isDark);
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => setDark(isDark());
    const observer = new MutationObserver(update);
    observer.observe(document.documentElement, { attributeFilter: ["data-theme"] });
    media.addEventListener("change", update);
    return () => {
      observer.disconnect();
      media.removeEventListener("change", update);
    };
  }, []);
  return dark;
}

/**
 * Elements from the document, completed for the scene. A text still empty (being typed on
 * another device) comes out deleted: it is left out, or its deletion would be written back.
 */
function restore(elements: readonly BoardElement[]): OrderedExcalidrawElement[] {
  return restoreElements(elements as unknown as ExcalidrawElement[], null, {
    repairBindings: true,
    refreshDimensions: true,
  }).filter((element) => !element.isDeleted);
}

/** The scene as written: a text being typed is not written while it is empty. */
function toWrite(elements: readonly ExcalidrawElement[]): SceneElement[] {
  return elements.map((element) =>
    element.type === "text" && !element.isDeleted && !element.text.trim()
      ? { ...element, isDeleted: true }
      : element,
  ) as unknown as SceneElement[];
}

function blobToDataUrl(blob: Blob): Promise<DataURL> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as DataURL);
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(blob);
  });
}

export default function WhiteboardCanvas({
  doc,
  editable,
  files,
  name,
  pages,
  onReady,
}: WhiteboardCanvasProps) {
  const dark = useDarkTheme();
  const sync = useMemo(() => new WhiteboardSync(doc), [doc]);
  const initial = useMemo(() => restore(sync.initial()), [sync]);
  const [api, setApi] = useState<ExcalidrawImperativeAPI | null>(null);
  const [picking, setPicking] = useState(false);
  const loading = useRef(new Set<string>());
  const filesRef = useRef(files);
  filesRef.current = files;

  // Images: the files not in the scene yet are read from Trameo (local copy or server).
  const loadImages = useRef((_api: ExcalidrawImperativeAPI) => {});
  loadImages.current = (current) => {
    const host = filesRef.current;
    if (!host) return;
    const known = current.getFiles();
    for (const element of current.getSceneElements()) {
      if (element.type !== "image" || !element.fileId) continue;
      const id = element.fileId;
      if (known[id] || loading.current.has(id)) continue;
      loading.current.add(id);
      void fetch(host.url(id))
        .then((response) => (response.ok ? response.blob() : Promise.reject(response.status)))
        .then(async (blob) => {
          const file: BinaryFileData = {
            id,
            dataURL: await blobToDataUrl(blob),
            mimeType: (blob.type || "image/png") as BinaryFileData["mimeType"],
            created: Date.now(),
          };
          current.addFiles([file]);
        })
        .catch(() => {
          // Not available yet (uploading elsewhere, offline): tried again at the next change.
          window.setTimeout(() => loading.current.delete(id), 5000);
        });
    }
  };

  // Writes of local changes, a few times per second.
  useEffect(() => {
    if (!api) return;
    let timer: number | null = null;
    const flush = () => {
      timer = null;
      if (!editable) return;
      sync.push(toWrite(api.getSceneElementsIncludingDeleted()));
      loadImages.current(api);
    };
    const offChange = api.onChange(() => {
      if (timer === null) timer = window.setTimeout(flush, WRITE_DELAY);
    });
    // Changes that came in between the first render and now.
    api.updateScene({
      elements: restore(sync.initial()),
      captureUpdate: CaptureUpdateAction.NEVER,
    });
    const offRemote = sync.observe((change) => {
      const elements = mergeRemote(api.getSceneElementsIncludingDeleted(), change, restore);
      api.updateScene({ elements, captureUpdate: CaptureUpdateAction.NEVER });
      loadImages.current(api);
    });
    loadImages.current(api);
    window.addEventListener("pagehide", flush);
    return () => {
      if (timer !== null) window.clearTimeout(timer);
      flush();
      offChange();
      offRemote();
      window.removeEventListener("pagehide", flush);
    };
  }, [api, sync, editable]);

  useEffect(() => {
    if (!api || !onReady) return;
    const options = () => ({
      elements: api.getSceneElements(),
      appState: { ...api.getAppState(), exportBackground: true },
      files: api.getFiles(),
    });
    onReady({
      png: () => exportToBlob({ ...options(), mimeType: "image/png" }),
      svg: async () => new XMLSerializer().serializeToString(await exportToSvg(options())),
    });
    return () => onReady(null);
  }, [api, onReady]);

  /** Adds elements at the center of the view, selected. */
  const insert = (skeleton: Parameters<typeof convertToExcalidrawElements>[0]) => {
    if (!api) return;
    const added = convertToExcalidrawElements(skeleton, { regenerateIds: true });
    api.updateScene({
      elements: [...api.getSceneElementsIncludingDeleted(), ...added],
      appState: {
        selectedElementIds: Object.fromEntries(added.slice(0, 1).map((e) => [e.id, true])),
      },
      captureUpdate: CaptureUpdateAction.IMMEDIATELY,
    });
  };

  const center = (width: number, height: number) => {
    const state = api?.getAppState();
    if (!state) return { x: 0, y: 0 };
    const zoom = state.zoom.value;
    return {
      x: -state.scrollX + state.width / 2 / zoom - width / 2,
      y: -state.scrollY + state.height / 2 / zoom - height / 2,
    };
  };

  const addNote = () => {
    insert([
      {
        type: "rectangle",
        ...center(200, 160),
        width: 200,
        height: 160,
        backgroundColor: NOTE_FILL,
        strokeColor: NOTE_STROKE,
        fillStyle: "solid",
        roughness: 0,
        roundness: { type: 3 },
        label: { text: t("Note"), fontSize: 20 },
      },
    ]);
  };

  const addPageCard = (page: { id: string; title: string }) => {
    setPicking(false);
    insert([
      {
        type: "rectangle",
        ...center(240, 64),
        width: 240,
        height: 64,
        backgroundColor: "#e7f5ff",
        strokeColor: "#1971c2",
        fillStyle: "solid",
        roughness: 0,
        roundness: { type: 3 },
        link: `/p/${page.id}`,
        label: { text: `📄 ${page.title}`, fontSize: 18 },
      },
    ]);
  };

  return (
    <div className="trameo-whiteboard relative h-full w-full" data-whiteboard-canvas>
      <Excalidraw
        excalidrawAPI={setApi}
        initialData={{
          elements: initial,
          appState: { viewBackgroundColor: "#ffffff", currentItemFontFamily: 5 },
          scrollToContent: true,
        }}
        viewModeEnabled={!editable}
        theme={dark ? "dark" : "light"}
        langCode={excalidrawLanguage()}
        name={name}
        generateIdForFile={(file) => {
          if (!files?.canUpload) throw new Error(t("Images cannot be added here."));
          try {
            return files.add(file).fileId as FileId;
          } catch (error) {
            files.report(error instanceof Error ? error.message : String(error));
            throw error;
          }
        }}
        onLinkOpen={(element, event) => {
          const match = element.link ? PAGE_LINK.exec(element.link) : null;
          if (match?.[1]) {
            event.preventDefault();
            navigateToPage(match[1]);
          }
        }}
        UIOptions={{
          canvasActions: {
            loadScene: editable,
            saveToActiveFile: false,
            toggleTheme: null,
            clearCanvas: editable,
          },
          tools: { image: editable && (files?.canUpload ?? false) },
        }}
        renderTopRightUI={() =>
          editable ? (
            <div className="flex items-center gap-1">
              <button
                type="button"
                className="trameo-whiteboard-tool"
                title={t("Sticky note")}
                aria-label={t("Sticky note")}
                onClick={addNote}
              >
                <StickyNote size={16} aria-hidden />
              </button>
              {pages && (
                <button
                  type="button"
                  className="trameo-whiteboard-tool"
                  title={t("Link to a page")}
                  aria-label={t("Link to a page")}
                  aria-expanded={picking}
                  onClick={() => setPicking((open) => !open)}
                >
                  <FileText size={16} aria-hidden />
                </button>
              )}
            </div>
          ) : null
        }
      >
        <MainMenu>
          {editable && <MainMenu.DefaultItems.LoadScene />}
          <MainMenu.DefaultItems.Export />
          <MainMenu.DefaultItems.SaveAsImage />
          <MainMenu.DefaultItems.SearchMenu />
          <MainMenu.DefaultItems.Help />
          {editable && <MainMenu.DefaultItems.ClearCanvas />}
          {editable && <MainMenu.Separator />}
          {editable && <MainMenu.DefaultItems.ChangeCanvasBackground />}
        </MainMenu>
      </Excalidraw>
      {picking && pages && (
        <PagePicker search={pages} onPick={addPageCard} onClose={() => setPicking(false)} />
      )}
    </div>
  );
}

function PagePicker({
  search,
  onPick,
  onClose,
}: {
  search: NonNullable<WhiteboardCanvasProps["pages"]>;
  onPick: (page: { id: string; title: string }) => void;
  onClose: () => void;
}) {
  const [query, setQuery] = useState("");
  const found = search(query);
  return (
    <div
      className="absolute top-14 right-3 z-10 w-72 rounded-lg border border-border bg-bg p-2 shadow-lg"
      role="dialog"
      aria-label={t("Link to a page")}
    >
      <input
        // biome-ignore lint/a11y/noAutofocus: the picker opens to type at once
        autoFocus
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape") onClose();
          if (event.key === "Enter" && found[0]) onPick(found[0]);
          event.stopPropagation();
        }}
        placeholder={t("Search a page…")}
        aria-label={t("Search a page")}
        className="mb-1 w-full rounded-md border border-border bg-bg-subtle px-2 py-1 text-[13px] outline-none focus:border-accent"
      />
      {/* biome-ignore lint/a11y/noRedundantRoles: Safari drops the list role of unstyled lists */}
      <ul role="list" className="max-h-64 overflow-y-auto">
        {found.map((page) => (
          <li key={page.id}>
            <button
              type="button"
              onClick={() => onPick(page)}
              className="w-full truncate rounded px-2 py-1 text-left text-[13px] hover:bg-bg-hover"
            >
              {page.title}
            </button>
          </li>
        ))}
        {found.length === 0 && (
          <li className="px-2 py-1 text-[13px] text-fg-faint">{t("No page.")}</li>
        )}
      </ul>
    </div>
  );
}
