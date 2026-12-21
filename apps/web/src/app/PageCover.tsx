/**
 * Cover image across the top of a page (#15): add (upload, paste, drop or an https
 * address), change, reposition by dragging, remove. Stored in the page entry of the
 * root document (`covers.ts`); the file goes through the same queue as the page files.
 */
import type { FileHost } from "@trameo/editor";
import { Button, cn, Popover, PopoverAnchor, PopoverContent } from "@trameo/ui";
import {
  DEFAULT_COVER_POSITION,
  isCoverUrl,
  type PageCover,
  setCover,
  setCoverPosition,
} from "@trameo/workspace";
import { ImagePlus, MoveVertical, Trash2, Upload } from "lucide-react";
import {
  type ClipboardEvent,
  type DragEvent,
  type FormEvent,
  type PointerEvent,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type * as Y from "yjs";
import { t } from "./i18n.ts";
import { shownMessage } from "./shown-error.ts";

const noop = () => {};
const remote = { state: "remote" } as const;

/**
 * A cover given by address, fetched by the server (#129): the reader's browser never
 * contacts the image's host.
 */
export function externalCoverSrc(url: string): string {
  return `/api/v1/covers/external?url=${encodeURIComponent(url)}`;
}

/** Address of the cover image, following the upload of a new file. */
function useCoverSrc(files: FileHost | null, cover: PageCover | null): string | null {
  const fileId = cover?.fileId ?? null;
  // Re-render when the local copy is replaced by the server one.
  useSyncExternalStore(
    (listener) => (files && fileId ? files.subscribe(fileId, listener) : noop),
    () => (files && fileId ? files.status(fileId) : remote),
  );
  if (!cover) return null;
  if (cover.url) return externalCoverSrc(cover.url);
  return files && fileId ? files.url(fileId) : null;
}

/** Popover to pick a cover: upload (or paste, drop) an image, or give an address. */
function CoverChooser({
  files,
  onPick,
}: {
  files: FileHost | null;
  onPick: (cover: PageCover) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [address, setAddress] = useState("");
  const [error, setError] = useState<string | null>(null);

  const upload = (file: File | undefined) => {
    if (!file) return;
    if (!file.type.startsWith("image/")) {
      setError(t("Choose an image."));
      return;
    }
    if (!files?.canUpload) {
      setError(t("Cannot add a file here."));
      return;
    }
    try {
      const record = files.add(file);
      onPick({
        fileId: record.fileId,
        name: record.name,
        url: null,
        position: DEFAULT_COVER_POSITION,
      });
    } catch (e) {
      setError(shownMessage(e, t("Image refused.")));
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const url = address.trim();
    if (!isCoverUrl(url)) {
      setError(t("Give an image address that starts with https://."));
      return;
    }
    onPick({ fileId: null, name: null, url, position: DEFAULT_COVER_POSITION });
  };

  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: drop and paste of an image file
    <div
      className="flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-3 p-1"
      onPaste={(event: ClipboardEvent) => {
        const file = [...event.clipboardData.files].find((f) => f.type.startsWith("image/"));
        if (file) {
          event.preventDefault();
          upload(file);
        }
      }}
      onDragOver={(event: DragEvent) => event.preventDefault()}
      onDrop={(event: DragEvent) => {
        event.preventDefault();
        upload(event.dataTransfer.files[0]);
      }}
    >
      <div className="flex flex-col gap-1.5">
        <Button
          size="sm"
          disabled={!files?.canUpload}
          onClick={() => input.current?.click()}
          className="justify-center"
        >
          <Upload className="size-3.5" />
          {t("Upload an image")}
        </Button>
        <p className="text-center text-[12px] text-fg-faint">
          {t("or paste it, or drop it here. Advised width: 1500 pixels at least.")}
        </p>
        <input
          ref={input}
          type="file"
          accept="image/*"
          hidden
          aria-label={t("Cover image")}
          onChange={(event) => upload(event.target.files?.[0])}
        />
      </div>
      <form onSubmit={submit} className="flex flex-col gap-1.5 border-t border-border pt-3">
        <label htmlFor="cover-address" className="text-[12px] text-fg-muted">
          {t("Or the address of an image on the web")}
        </label>
        <div className="flex gap-1.5">
          <input
            id="cover-address"
            value={address}
            onChange={(event) => setAddress(event.target.value)}
            placeholder="https://…"
            className="h-8 min-w-0 flex-1 rounded-md border border-border bg-bg px-2 text-[13px] outline-none focus:border-accent"
          />
          <Button size="sm" type="submit">
            {t("Confirm")}
          </Button>
        </div>
      </form>
      {error && (
        <p role="alert" className="text-[12px] text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

/** "Ajouter une couverture" button of the hover bar above the title. */
export function AddCoverButton({
  doc,
  pageId,
  files,
}: {
  doc: Y.Doc;
  pageId: string;
  files: FileHost | null;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverAnchor asChild>
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="flex items-center gap-1.5 rounded px-2 py-1 hover:bg-bg-hover hover:text-fg"
        >
          <ImagePlus className="size-4" />
          {t("Add a cover")}
        </button>
      </PopoverAnchor>
      <PopoverContent className="w-auto p-2" aria-label={t("Page cover")}>
        <CoverChooser
          files={files}
          onPick={(cover) => {
            setCover(doc, pageId, cover);
            setOpen(false);
          }}
        />
      </PopoverContent>
    </Popover>
  );
}

export function CoverBanner({
  doc,
  pageId,
  cover,
  files,
  editable,
}: {
  doc: Y.Doc;
  pageId: string;
  cover: PageCover;
  files: FileHost | null;
  editable: boolean;
}) {
  const src = useCoverSrc(files, cover);
  const [chooser, setChooser] = useState(false);
  // While repositioning: the position shown, saved only on "Enregistrer".
  const [moving, setMoving] = useState<number | null>(null);
  const drag = useRef<{ y: number; start: number } | null>(null);
  const frame = useRef<HTMLDivElement>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const position = moving ?? cover.position;

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (moving === null) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { y: event.clientY, start: moving };
  };
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag.current || !frame.current) return;
    // Dragging the image down shows its upper part: the position goes towards 0.
    const height = frame.current.clientHeight || 1;
    const delta = ((event.clientY - drag.current.y) / height) * 100;
    setMoving(Math.min(100, Math.max(0, drag.current.start - delta)));
  };
  const endDrag = () => {
    drag.current = null;
  };

  return (
    <Popover open={chooser} onOpenChange={setChooser}>
      <div
        ref={frame}
        data-page-cover
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        className={cn(
          "group/cover relative h-[30vh] max-h-[280px] min-h-[140px] w-full overflow-hidden bg-bg-subtle print:h-48",
          moving !== null && "cursor-grab touch-none active:cursor-grabbing",
        )}
      >
        {src && failed !== src ? (
          <img
            src={src}
            alt=""
            draggable={false}
            referrerPolicy="no-referrer"
            onError={() => setFailed(src)}
            className="size-full select-none object-cover"
            style={{ objectPosition: `center ${position}%` }}
          />
        ) : (
          <div className="grid size-full place-items-center text-[12px] text-fg-faint">
            {src ? t("Cover image unavailable") : t("Image not available yet")}
          </div>
        )}
        {moving !== null && (
          <div className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2 text-center">
            <span className="rounded bg-black/55 px-2 py-1 text-[12px] text-white">
              {t("Drag the image to reposition it")}
            </span>
          </div>
        )}
        {editable && (
          <PopoverAnchor asChild>
            <div
              className={cn(
                "absolute right-3 bottom-3 flex gap-1 opacity-0 transition-opacity print:hidden",
                "group-hover/cover:opacity-100 focus-within:opacity-100 [@media(hover:none)]:opacity-100",
                (moving !== null || chooser) && "opacity-100",
              )}
            >
              {moving === null ? (
                <>
                  <CoverButton onClick={() => setChooser(true)}>
                    {t("Change the cover")}
                  </CoverButton>
                  <CoverButton onClick={() => setMoving(cover.position)}>
                    <MoveVertical className="size-3.5" />
                    {t("Reposition")}
                  </CoverButton>
                  <CoverButton
                    label={t("Remove the cover")}
                    onClick={() => setCover(doc, pageId, null)}
                  >
                    <Trash2 className="size-3.5" />
                  </CoverButton>
                </>
              ) : (
                <>
                  <CoverButton
                    label={t("Move the image up")}
                    onClick={() => setMoving(Math.max(0, moving - 5))}
                  >
                    ↑
                  </CoverButton>
                  <CoverButton
                    label={t("Move the image down")}
                    onClick={() => setMoving(Math.min(100, moving + 5))}
                  >
                    ↓
                  </CoverButton>
                  <CoverButton
                    onClick={() => {
                      setCoverPosition(doc, pageId, moving);
                      setMoving(null);
                    }}
                  >
                    {t("Save the position")}
                  </CoverButton>
                  <CoverButton onClick={() => setMoving(null)}>{t("Cancel")}</CoverButton>
                </>
              )}
            </div>
          </PopoverAnchor>
        )}
      </div>
      <PopoverContent align="end" className="w-auto p-2" aria-label={t("Page cover")}>
        <CoverChooser
          files={files}
          onPick={(next) => {
            setCover(doc, pageId, next);
            setChooser(false);
          }}
        />
      </PopoverContent>
    </Popover>
  );
}

function CoverButton({
  onClick,
  label,
  children,
}: {
  onClick: () => void;
  label?: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={onClick}
      onPointerDown={(event) => event.stopPropagation()}
      className="flex h-7 items-center gap-1 rounded-md bg-bg/90 px-2 text-[12px] font-medium text-fg shadow-sm backdrop-blur hover:bg-bg"
    >
      {children}
    </button>
  );
}
