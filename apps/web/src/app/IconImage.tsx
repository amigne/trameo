/**
 * Image tab of the icon picker (#22): upload, paste or drop an image, cropped to a square
 * PNG of 256 pixels before it goes through the file queue (ADR 0008), or reuse an image
 * another page of the workspace has as icon.
 */
import { fileIcon, IconGlyph, parseIcon, useIconFiles } from "@trameo/editor";
import { Button, cn } from "@trameo/ui";
import { Upload } from "lucide-react";
import { type ClipboardEvent, type DragEvent, useMemo, useRef, useState } from "react";
import { t } from "./i18n.ts";
import { useWorkspace } from "./workspace.tsx";

/** Side of the stored square, in pixels: sharp at the 48-pixel header on dense screens. */
export const ICON_IMAGE_SIZE = 256;

/** The middle square of an image, as a PNG of `ICON_IMAGE_SIZE` pixels at most. */
export async function squareIcon(file: Blob): Promise<File> {
  const bitmap = await createImageBitmap(file);
  try {
    const side = Math.min(bitmap.width, bitmap.height);
    const size = Math.min(ICON_IMAGE_SIZE, side);
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("canvas");
    context.drawImage(
      bitmap,
      (bitmap.width - side) / 2,
      (bitmap.height - side) / 2,
      side,
      side,
      0,
      0,
      size,
      size,
    );
    const png = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/png"));
    if (!png) throw new Error("png");
    return new File([png], "icon.png", { type: "image/png" });
  } finally {
    bitmap.close();
  }
}

export function ImageIconPanel({
  value,
  onPick,
}: {
  value: string | null;
  onPick: (icon: string) => void;
}) {
  const files = useIconFiles();
  const { tree } = useWorkspace();
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const current = parseIcon(value);

  // Images other pages of the workspace already have as icon, each once.
  const used = useMemo(() => {
    const found = new Set<string>();
    for (const page of tree.pages.values()) {
      if (parseIcon(page.icon)?.kind === "file" && page.icon) found.add(page.icon);
    }
    return [...found];
  }, [tree]);

  const upload = async (file: File | undefined) => {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setError(t("Choose an image."));
      return;
    }
    if (!files?.canUpload) {
      setError(t("Cannot add a file here."));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const record = files.add(await squareIcon(file));
      onPick(fileIcon(record.fileId));
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : t("Image refused."));
    } finally {
      setBusy(false);
    }
  };

  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: drop and paste of an image file
    <div
      className="flex h-full flex-col gap-3 p-1"
      onPaste={(event: ClipboardEvent) => {
        const file = [...event.clipboardData.files].find((f) => f.type.startsWith("image/"));
        if (file) {
          event.preventDefault();
          void upload(file);
        }
      }}
      onDragOver={(event: DragEvent) => event.preventDefault()}
      onDrop={(event: DragEvent) => {
        event.preventDefault();
        void upload(event.dataTransfer.files[0]);
      }}
    >
      <div className="flex flex-col gap-1.5">
        <Button
          size="sm"
          disabled={!files?.canUpload || busy}
          onClick={() => input.current?.click()}
          className="justify-center"
        >
          <Upload className="size-3.5" />
          {t("Upload an image")}
        </Button>
        <p className="text-center text-[12px] text-fg-faint">
          {t("or paste it, or drop it here. It is cropped to a square.")}
        </p>
        <input
          ref={input}
          type="file"
          accept="image/*"
          hidden
          aria-label={t("Icon image")}
          onChange={(event) => void upload(event.target.files?.[0])}
        />
      </div>
      {error && (
        <p role="alert" className="text-[12px] text-danger">
          {error}
        </p>
      )}
      {used.length > 0 && (
        <section aria-label={t("Images of the workspace")} className="flex flex-col gap-1">
          <h3 className="px-1 text-[11px] font-medium text-fg-faint uppercase">
            {t("Images of the workspace")}
          </h3>
          <div className="grid grid-cols-9">
            {used.map((icon) => (
              <button
                key={icon}
                type="button"
                data-icon-choice
                aria-label={t("Image icon")}
                onClick={() => onPick(icon)}
                className={cn(
                  "grid aspect-square place-items-center rounded hover:bg-bg-hover focus-visible:bg-bg-hover focus-visible:outline-none",
                  current?.kind === "file" && value === icon && "bg-bg-active",
                )}
              >
                <IconGlyph icon={icon} size={22} />
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
