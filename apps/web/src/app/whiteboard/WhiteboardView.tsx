/**
 * A whiteboard opened as an item of the tree (ADR 0029): its title, then the canvas on
 * the whole height of the window.
 */
import { IconGlyph } from "@trameo/editor";
import { Button, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from "@trameo/ui";
import { purgePage, restorePage, titleText, trashPage } from "@trameo/workspace";
import {
  FileImage,
  FileType,
  FolderInput,
  MoreHorizontal,
  PenTool,
  Printer,
  Trash2,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Header } from "../Header.tsx";
import { t } from "../i18n.ts";
import { MoveToDialog } from "../moves.tsx";
import { usePrintTitle } from "../print.tsx";
import { useDocument } from "../sync.ts";
import { TitleInput } from "../TitleInput.tsx";
import { TrashBanner } from "../TrashBanner.tsx";
import { notify } from "../toasts.tsx";
import { consumeTitleFocus } from "../ui-state.ts";
import { pageLabel, useWorkspace } from "../workspace.tsx";
import type { WhiteboardExporter } from "./types.ts";
import { download, Whiteboard } from "./Whiteboard.tsx";

function fileName(title: string, extension: string): string {
  return `${title.replace(/[\\/:*?"<>|]/g, "-") || "whiteboard"}.${extension}`;
}

export function WhiteboardView({
  whiteboardId,
  onExpand,
}: {
  whiteboardId: string;
  onExpand?: (() => void) | undefined;
}) {
  const workspace = useWorkspace();
  const { doc: root, tree, canWrite, synced } = workspace;
  const record = tree.get(whiteboardId);
  // Opened here too, for the "saved" indicator of the header.
  const board = useDocument(record ? whiteboardId : null);
  const [focusTitle] = useState(() => consumeTitleFocus(whiteboardId));
  const [exporter, setExporter] = useState<WhiteboardExporter | null>(null);
  const [moving, setMoving] = useState(false);
  const onReady = useCallback((value: WhiteboardExporter | null) => setExporter(value), []);
  const inTrash = tree.isInTrash(whiteboardId);
  const editable = canWrite && !inTrash;
  const label = record ? pageLabel(record.title) : "";
  // The board drawn as an image, shown instead of the canvas while printing.
  const [printUrl, setPrintUrl] = useState<string | null>(null);
  usePrintTitle(label);

  useEffect(() => {
    document.title = `${label} · Trameo`;
  }, [label]);

  useEffect(() => {
    if (!printUrl) return;
    const done = () => setPrintUrl(null);
    window.addEventListener("afterprint", done);
    // The image must be decoded before the print window takes its snapshot.
    const image = new Image();
    image.onload = () => window.print();
    image.src = printUrl;
    return () => {
      window.removeEventListener("afterprint", done);
      URL.revokeObjectURL(printUrl);
    };
  }, [printUrl]);

  if (!record || !root) return null;
  const text = titleText(root, whiteboardId);
  const crumbs = [...tree.ancestors(whiteboardId), record].map((p) => ({
    id: p.id,
    label: pageLabel(p.title),
  }));

  const exportAs = async (kind: "png" | "svg") => {
    if (!exporter) return;
    try {
      const blob =
        kind === "png"
          ? await exporter.png()
          : new Blob([await exporter.svg()], { type: "image/svg+xml" });
      download(blob, fileName(label, kind));
    } catch (error) {
      notify(t("Export failed: {{error}}", { error: String(error) }), "error");
    }
  };

  const print = async () => {
    if (!exporter) return;
    try {
      const svg = new Blob([await exporter.svg()], { type: "image/svg+xml" });
      setPrintUrl(URL.createObjectURL(svg));
    } catch (error) {
      notify(t("Export failed: {{error}}", { error: String(error) }), "error");
    }
  };

  return (
    <>
      <Header
        onExpand={onExpand}
        crumbs={crumbs}
        synced={synced && board.synced}
        actions={
          <Menu>
            <MenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label={t("Whiteboard actions")}>
                <MoreHorizontal className="size-4" />
              </Button>
            </MenuTrigger>
            <MenuContent align="end">
              <MenuItem icon={FileImage} disabled={!exporter} onSelect={() => void exportAs("png")}>
                {t("Export as PNG")}
              </MenuItem>
              <MenuItem icon={FileType} disabled={!exporter} onSelect={() => void exportAs("svg")}>
                {t("Export as SVG")}
              </MenuItem>
              <MenuItem icon={Printer} disabled={!exporter} onSelect={() => void print()}>
                {t("Export as PDF (print)")}
              </MenuItem>
              {editable && (
                <>
                  <MenuItem icon={FolderInput} onSelect={() => setMoving(true)}>
                    {t("Move to…")}
                  </MenuItem>
                  <MenuSeparator />
                  <MenuItem icon={Trash2} danger onSelect={() => trashPage(root, whiteboardId)}>
                    {t("Move to the trash")}
                  </MenuItem>
                </>
              )}
            </MenuContent>
          </Menu>
        }
      />
      {!canWrite && (
        <div className="border-y border-border bg-bg-subtle px-4 py-1.5 text-center text-[12px] text-fg-muted">
          {t("Read only: your role in this workspace does not allow changing pages.")}
        </div>
      )}
      {inTrash && canWrite && (
        <TrashBanner
          what={t("This whiteboard")}
          onRestore={() => restorePage(root, whiteboardId)}
          onPurge={() => {
            purgePage(root, whiteboardId);
            window.history.back();
          }}
        />
      )}
      <main className="flex min-h-0 flex-1 flex-col">
        <div className="flex items-center gap-2 px-6 pt-3 pb-2 sm:px-12">
          {record.icon ? (
            <IconGlyph icon={record.icon} size={24} />
          ) : (
            <PenTool className="size-5 shrink-0 text-fg-faint" aria-hidden />
          )}
          <div className="min-w-0 flex-1 [&_textarea]:!text-[22px] [&_textarea]:!leading-tight">
            {text && (
              <TitleInput
                text={text}
                autoFocus={focusTitle && editable}
                readOnly={!editable}
                placeholder={t("Untitled whiteboard")}
                label={t("Whiteboard title")}
                onSubmit={() => {
                  if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
                }}
              />
            )}
          </div>
        </div>
        <div className="min-h-0 flex-1 border-t border-border print:hidden">
          <Whiteboard whiteboardId={whiteboardId} editable={editable} onReady={onReady} />
        </div>
        {printUrl && (
          <img src={printUrl} alt={label} className="trameo-whiteboard-print hidden print:block" />
        )}
      </main>
      <MoveToDialog root={root} pageIds={[whiteboardId]} open={moving} onOpenChange={setMoving} />
    </>
  );
}
