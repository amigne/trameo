/**
 * A whiteboard canvas, loaded on demand, with what every place showing one needs: the
 * document, the files, the pages to link to and the exports (ADR 0029).
 */
// Before Excalidraw is loaded: the address of its fonts, read when its module is evaluated.
import "./asset-path.ts";
import { lazy, Suspense, useMemo } from "react";
import { useInstance } from "../api.ts";
import { useFileHost } from "../files.ts";
import { t } from "../i18n.ts";
import { useDocument } from "../sync.ts";
import { pageLabel, useWorkspace } from "../workspace.tsx";
import type { PageChoice, WhiteboardExporter } from "./types.ts";

const WhiteboardCanvas = lazy(() => import("./WhiteboardCanvas.tsx"));

function Waiting({ label }: { label: string }) {
  return <div className="grid h-full place-items-center text-[13px] text-fg-faint">{label}</div>;
}

/** Saves a blob under a file name. */
export function download(blob: Blob, name: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export function Whiteboard({
  whiteboardId,
  editable,
  onReady,
}: {
  whiteboardId: string;
  editable: boolean;
  onReady?: ((exporter: WhiteboardExporter | null) => void) | undefined;
}) {
  const workspace = useWorkspace();
  const { tree, canWrite } = workspace;
  const record = tree.get(whiteboardId);
  const board = useDocument(record ? whiteboardId : null);
  const instance = useInstance();
  const canEdit = canWrite && editable && !tree.isInTrash(whiteboardId);
  const files = useFileHost(
    workspace.info?.id ?? null,
    canEdit,
    instance.data?.max_upload_bytes ?? null,
  );
  const pages = useMemo(() => {
    return (query: string): PageChoice[] => {
      const q = query.trim().toLowerCase();
      return [...tree.pages.values()]
        .filter(
          (p) =>
            p.kind === "page" &&
            !tree.isInTrash(p.id) &&
            pageLabel(p.title).toLowerCase().includes(q),
        )
        .slice(0, 20)
        .map((p) => ({ id: p.id, title: pageLabel(p.title) }));
    };
  }, [tree]);
  const doc = board.document?.doc ?? null;
  if (!record) return null;
  if (board.denied === "read") return <Waiting label={t("This whiteboard is not accessible.")} />;
  // The local copy first: otherwise the canvas would start empty and fill afterwards.
  if (!doc || !board.loaded) return <Waiting label={t("Loading the whiteboard…")} />;
  return (
    <Suspense fallback={<Waiting label={t("Loading the whiteboard…")} />}>
      <WhiteboardCanvas
        key={whiteboardId}
        doc={doc}
        editable={canEdit && board.denied !== "write"}
        files={files}
        name={pageLabel(record.title)}
        pages={canEdit ? pages : undefined}
        onReady={onReady}
      />
    </Suspense>
  );
}
