/**
 * Media blocks (ADR 0008): image, video, audio, PDF and file.
 *
 * Each block carries the id of an attached file (`fileId`) and what it needs to show it
 * without the server (name, type, size). Image, video and audio have a caption (inline
 * content). Addresses and upload state come from the editor's `FileHost`.
 */
import { type Editor, Extension, mergeAttributes, Node } from "@tiptap/core";
import { Plugin, PluginKey } from "@tiptap/pm/state";
import {
  NodeViewContent,
  type NodeViewProps,
  NodeViewWrapper,
  ReactNodeViewRenderer,
} from "@tiptap/react";
import {
  type BlockDefinition,
  type BlockNode,
  escapeLineStart,
  exportPath,
  type FileStatus,
  fileHostOf,
  fileIdOf,
  formatSize,
  type IconComponent,
  type MarkdownContext,
  useEditable,
  useFile,
} from "@trameo/editor";
import {
  AlignCenter,
  AlignLeft,
  AlignRight,
  Download,
  ExternalLink,
  FileArchive,
  FileAudio,
  File as FileIcon,
  FileImage,
  FileSpreadsheet,
  FileText,
  FileVideo,
  ImageIcon,
  Music,
  Paperclip,
  RotateCw,
  Type,
  Video,
} from "lucide-react";
import {
  type ReactNode,
  type PointerEvent as ReactPointerEvent,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { msg, t } from "./i18n.ts";

const MEDIA = msg("Media");

export type MediaKind = "image" | "video" | "audio" | "pdf" | "file";

/** Images that browsers can show; the others (TIFF, HEIC…) stay files. */
const IMAGE_TYPES = new Set([
  "image/png",
  "image/jpeg",
  "image/gif",
  "image/webp",
  "image/avif",
  "image/svg+xml",
  "image/bmp",
  "image/x-icon",
]);

/** Block suited to a file type. */
export function mediaKindOf(mime: string): MediaKind {
  const type = mime.toLowerCase();
  if (IMAGE_TYPES.has(type)) return "image";
  if (type.startsWith("video/")) return "video";
  if (type.startsWith("audio/")) return "audio";
  if (type === "application/pdf") return "pdf";
  return "file";
}

// --- Attributs ------------------------------------------------------------------

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function num(value: unknown): number | null {
  const n = typeof value === "number" ? value : Number(value);
  return value === null || value === undefined || value === "" || !Number.isFinite(n) ? null : n;
}

type AttrSpec = {
  default: unknown;
  parseHTML: (element: HTMLElement) => unknown;
  renderHTML: (attributes: Record<string, unknown>) => Record<string, string>;
};

function dataAttr(name: string, key: string, parse: (raw: string | null) => unknown): AttrSpec {
  return {
    default: parse(null),
    parseHTML: (element) => parse(element.getAttribute(`data-${key}`)),
    renderHTML: (attributes) => {
      const value = attributes[name];
      return value === null || value === undefined || value === ""
        ? {}
        : { [`data-${key}`]: String(value) };
    },
  };
}

const parseText = (raw: string | null) => raw ?? "";
const parseNumber = (raw: string | null) => num(raw);
const parseId = (raw: string | null) => fileIdOf({ fileId: raw });

function fileAttributes(): Record<string, AttrSpec> {
  return {
    fileId: dataAttr("fileId", "file-id", parseId),
    name: dataAttr("name", "name", parseText),
    mime: dataAttr("mime", "mime", parseText),
    size: dataAttr("size", "size", parseNumber),
  };
}

const ALIGNS = ["left", "center", "right"] as const;
type Align = (typeof ALIGNS)[number];

function alignOf(value: unknown): Align {
  return ALIGNS.includes(value as Align) ? (value as Align) : "center";
}

// --- Markdown -------------------------------------------------------------------

function fileLink(node: BlockNode, ctx: MarkdownContext, image: boolean): string {
  const name = str(node.attrs?.name);
  const id = fileIdOf(node.attrs);
  const label = ctx.escape(image ? str(node.attrs?.alt) : name);
  const link = id === null ? label : `${image ? "!" : ""}[${label}](${exportPath(id, name)})`;
  const caption = node.content?.length ? escapeLineStart(ctx.inline(node)) : "";
  return [link, caption].filter(Boolean).join("\n\n");
}

function fileText(node: BlockNode, ctx: MarkdownContext, key: "name" | "alt"): string {
  const caption = (node.content ?? []).map((child) => ctx.text(child)).join("");
  return [str(node.attrs?.[key]), caption].filter(Boolean).join("\n");
}

// --- State of a file ----------------------------------------------------------

const RETRY_DELAYS = [2_000, 5_000, 10_000, 20_000];

/** Display address, with a new attempt when the file is not on the server yet. */
function useSource(editor: Editor, fileId: string | null) {
  const file = useFile(editor, fileId);
  const [failedFor, setFailedFor] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const failed = file.url !== null && failedFor === file.url;
  // Not uploaded yet from the original device (often: the upload is in progress): try
  // again quickly at first, then every 20 seconds.
  useEffect(() => {
    if (!failed) return;
    const delay = RETRY_DELAYS[Math.min(attempt, RETRY_DELAYS.length - 1)];
    const timer = window.setTimeout(() => {
      setFailedFor(null);
      setAttempt((n) => n + 1);
    }, delay);
    return () => window.clearTimeout(timer);
  }, [failed, attempt]);
  const remote = file.url !== null && !file.url.startsWith("blob:");
  const src =
    file.url === null ? null : remote && attempt > 0 ? `${file.url}?essai=${attempt}` : file.url;
  const url = file.url;
  const onError = useCallback(() => setFailedFor(url), [url]);
  return {
    ...file,
    src,
    failed,
    onError,
    retry: () => {
      setFailedFor(null);
      setAttempt((n) => n + 1);
      if (fileId) fileHostOf(editor)?.retry(fileId);
    },
  };
}

type Availability = "checking" | "yes" | "no";

/**
 * For blocks without an element that reports failure (PDF, file): checks that the server
 * has the file by asking for its first byte, before showing it in a frame.
 */
function useAvailable(src: string | null, onError: () => void, failed: boolean): Availability {
  const [confirmed, setConfirmed] = useState<string | null>(null);
  useEffect(() => {
    if (!src || src.startsWith("blob:")) return;
    const controller = new AbortController();
    fetch(src, { headers: { Range: "bytes=0-0" }, signal: controller.signal })
      .then((response) => {
        if (response.ok) setConfirmed(src);
        else onError();
        void response.body?.cancel();
      })
      .catch(() => {
        if (!controller.signal.aborted) onError();
      });
    return () => controller.abort();
  }, [src, onError]);
  if (failed) return "no";
  return src !== null && (src.startsWith("blob:") || confirmed === src) ? "yes" : "checking";
}

function statusText(status: FileStatus): string | null {
  if (status.state === "local") {
    return status.online
      ? t("Uploading… {{percent}}%", { percent: Math.round(status.progress * 100) })
      : t("Waiting for the network · kept on this device");
  }
  if (status.state === "error") return status.message;
  return null;
}

function StatusBadge({ status, onRetry }: { status: FileStatus; onRetry: () => void }) {
  const text = statusText(status);
  if (!text) return null;
  return (
    <span className="trameo-media-status" data-state={status.state} role="status">
      {text}
      {status.state === "error" && (
        <button type="button" onClick={onRetry} className="trameo-media-link">
          {t("Retry")}
        </button>
      )}
    </span>
  );
}

function Unavailable({
  icon,
  name,
  missing,
  onRetry,
}: {
  icon: ReactNode;
  name: string;
  missing: boolean;
  onRetry?: () => void;
}) {
  return (
    <div className="trameo-media-empty" role="note">
      {icon}
      <span>
        {missing ? (
          name ? (
            t("Missing file: {{name}}.", { name })
          ) : (
            t("Missing file.")
          )
        ) : (
          <>
            {name ? <strong>{name}</strong> : t("This file")}{" "}
            {t(
              "is not available yet: it will appear once the device where it was added has uploaded it.",
            )}
          </>
        )}
      </span>
      {onRetry && (
        <button type="button" onClick={onRetry} className="trameo-media-link">
          <RotateCw size={14} /> {t("Retry")}
        </button>
      )}
    </div>
  );
}

function ToolButton({
  label,
  onClick,
  active,
  children,
}: {
  label: string;
  onClick: () => void;
  active?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      className="trameo-media-tool"
      aria-label={label}
      aria-pressed={active}
      title={label}
      onMouseDown={(event) => event.preventDefault()}
      onClick={onClick}
    >
      {children}
    </button>
  );
}

function DownloadLink({ href, name }: { href: string | null; name: string }) {
  if (!href) return null;
  return (
    <a
      className="trameo-media-tool"
      href={href}
      download={name || true}
      aria-label={t("Download {{name}}", { name })}
      title={t("Download")}
    >
      <Download size={15} />
    </a>
  );
}

/** Dragging a handle: `onMove` receives the movement since the start of the gesture. */
function dragHandler(
  onMove: (delta: { x: number; y: number }) => void,
  onEnd: () => void,
): (event: ReactPointerEvent) => void {
  return (event) => {
    event.preventDefault();
    event.stopPropagation();
    const target = event.currentTarget as HTMLElement;
    const start = { x: event.clientX, y: event.clientY };
    target.setPointerCapture(event.pointerId);
    document.body.classList.add("trameo-resizing");
    const move = (e: PointerEvent) => onMove({ x: e.clientX - start.x, y: e.clientY - start.y });
    const up = () => {
      target.removeEventListener("pointermove", move);
      target.removeEventListener("pointerup", up);
      target.removeEventListener("pointercancel", up);
      document.body.classList.remove("trameo-resizing");
      onEnd();
    };
    target.addEventListener("pointermove", move);
    target.addEventListener("pointerup", up);
    target.addEventListener("pointercancel", up);
  };
}

// --- Image ----------------------------------------------------------------------

const MIN_WIDTH = 80;

function ImageView({ node, editor, updateAttributes, selected }: NodeViewProps) {
  const fileId = fileIdOf(node.attrs);
  const source = useSource(editor, fileId);
  const editable = useEditable(editor);
  const name = str(node.attrs.name);
  const alt = str(node.attrs.alt);
  const align = alignOf(node.attrs.align);
  const stored = num(node.attrs.width);
  const naturalWidth = num(node.attrs.naturalWidth);
  const naturalHeight = num(node.attrs.naturalHeight);
  const frame = useRef<HTMLDivElement>(null);
  const [dragging, setDragging] = useState<number | null>(null);
  const [editingAlt, setEditingAlt] = useState(false);
  const width = dragging ?? stored;
  const drag = useRef({ start: 0, current: null as number | null });

  const onHandle = (side: "left" | "right") => (event: ReactPointerEvent) => {
    const container = frame.current?.parentElement?.clientWidth ?? 720;
    drag.current = { start: frame.current?.getBoundingClientRect().width ?? 0, current: null };
    dragHandler(
      ({ x }) => {
        const factor = (align === "center" ? 2 : 1) * (side === "left" ? -1 : 1);
        const next = Math.min(Math.max(drag.current.start + x * factor, MIN_WIDTH), container);
        drag.current.current = Math.round(next);
        setDragging(drag.current.current);
      },
      () => {
        const final = drag.current.current;
        setDragging(null);
        if (final !== null) updateAttributes({ width: final >= container ? null : final });
      },
    )(event);
  };

  return (
    <NodeViewWrapper
      as="figure"
      className="trameo-media trameo-image"
      data-align={align}
      data-selected={selected || undefined}
    >
      <div
        ref={frame}
        className="trameo-image-frame"
        contentEditable={false}
        // Without a chosen width, a small image keeps its size instead of being stretched.
        style={{
          width: width ? `${width}px` : naturalWidth ? `${naturalWidth}px` : undefined,
        }}
      >
        {!fileId ? (
          <Unavailable icon={<ImageIcon size={18} />} name={name} missing />
        ) : source.src && !source.failed ? (
          <img
            src={source.src}
            alt={alt}
            draggable={false}
            style={{
              aspectRatio:
                naturalWidth && naturalHeight ? `${naturalWidth} / ${naturalHeight}` : undefined,
            }}
            onLoad={(event) => {
              const img = event.currentTarget;
              if (
                editable &&
                img.naturalWidth &&
                (img.naturalWidth !== naturalWidth || img.naturalHeight !== naturalHeight)
              ) {
                updateAttributes({
                  naturalWidth: img.naturalWidth,
                  naturalHeight: img.naturalHeight,
                });
              }
            }}
            onError={source.onError}
          />
        ) : (
          <Unavailable
            icon={<ImageIcon size={18} />}
            name={name}
            missing={false}
            onRetry={source.retry}
          />
        )}
        {editable && fileId && (
          <>
            <span
              className="trameo-image-handle"
              data-side="left"
              aria-hidden
              onPointerDown={onHandle("left")}
            />
            <span
              className="trameo-image-handle"
              data-side="right"
              aria-hidden
              onPointerDown={onHandle("right")}
            />
          </>
        )}
        {fileId && (
          <div className="trameo-media-toolbar">
            {editable &&
              ALIGNS.map((value) => {
                const Icon =
                  value === "left" ? AlignLeft : value === "center" ? AlignCenter : AlignRight;
                const label =
                  value === "left"
                    ? t("Align left")
                    : value === "center"
                      ? t("Center")
                      : t("Align right");
                return (
                  <ToolButton
                    key={value}
                    label={label}
                    active={align === value}
                    onClick={() => updateAttributes({ align: value })}
                  >
                    <Icon size={15} />
                  </ToolButton>
                );
              })}
            {editable && (
              <ToolButton
                label={t("Alternative text")}
                active={editingAlt}
                onClick={() => setEditingAlt((v) => !v)}
              >
                <Type size={15} />
              </ToolButton>
            )}
            <DownloadLink href={source.downloadUrl} name={name} />
          </div>
        )}
        {editingAlt && editable && (
          <input
            className="trameo-image-alt"
            // biome-ignore lint/a11y/noAutofocus: opened on request, one types in it at once
            autoFocus
            value={alt}
            placeholder={t("Describe the image for those who cannot see it")}
            aria-label={t("Image alternative text")}
            onChange={(event) => updateAttributes({ alt: event.target.value })}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === "Escape") {
                event.preventDefault();
                setEditingAlt(false);
                editor.commands.focus();
              }
            }}
            onBlur={() => setEditingAlt(false)}
          />
        )}
        <StatusBadge status={source.status} onRetry={source.retry} />
      </div>
      <NodeViewContent<"figcaption">
        as="figcaption"
        className="trameo-media-caption"
        data-empty={node.content.size === 0 || undefined}
      />
    </NodeViewWrapper>
  );
}

// --- Video and audio -----------------------------------------------------------------

function PlayerView({ node, editor, selected }: NodeViewProps) {
  const video = node.type.name === "video";
  const fileId = fileIdOf(node.attrs);
  const source = useSource(editor, fileId);
  const name = str(node.attrs.name);
  const Icon = video ? Video : Music;
  return (
    <NodeViewWrapper
      as="figure"
      className={`trameo-media trameo-player trameo-${node.type.name}`}
      data-selected={selected || undefined}
    >
      <div className="trameo-player-frame" contentEditable={false}>
        {!fileId ? (
          <Unavailable icon={<Icon size={18} />} name={name} missing />
        ) : source.src && !source.failed ? (
          video ? (
            // biome-ignore lint/a11y/useMediaCaption: subtitles not handled for now
            <video src={source.src} controls preload="metadata" onError={source.onError} />
          ) : (
            <>
              <span className="trameo-player-name">
                <Icon size={15} /> {name}
              </span>
              {/* biome-ignore lint/a11y/useMediaCaption: sound recording without text */}
              <audio src={source.src} controls preload="metadata" onError={source.onError} />
            </>
          )
        ) : (
          <Unavailable
            icon={<Icon size={18} />}
            name={name}
            missing={false}
            onRetry={source.retry}
          />
        )}
        {fileId && (
          <div className="trameo-media-toolbar">
            <DownloadLink href={source.downloadUrl} name={name} />
          </div>
        )}
        <StatusBadge status={source.status} onRetry={source.retry} />
      </div>
      <NodeViewContent<"figcaption">
        as="figcaption"
        className="trameo-media-caption"
        data-empty={node.content.size === 0 || undefined}
      />
    </NodeViewWrapper>
  );
}

// --- PDF ------------------------------------------------------------------------

const PDF_HEIGHT = 640;

function PdfView({ node, editor, updateAttributes, selected }: NodeViewProps) {
  const fileId = fileIdOf(node.attrs);
  const editable = useEditable(editor);
  const source = useSource(editor, fileId);
  const available = useAvailable(source.src, source.onError, source.failed);
  const name = str(node.attrs.name);
  const size = num(node.attrs.size);
  const stored = num(node.attrs.height) ?? PDF_HEIGHT;
  const [dragging, setDragging] = useState<number | null>(null);
  const height = dragging ?? stored;
  const drag = useRef({ start: stored, current: null as number | null });
  const onHandle = (event: ReactPointerEvent) => {
    drag.current = { start: stored, current: null };
    dragHandler(
      ({ y }) => {
        drag.current.current = Math.round(Math.min(Math.max(drag.current.start + y, 200), 2000));
        setDragging(drag.current.current);
      },
      () => {
        const final = drag.current.current;
        setDragging(null);
        if (final !== null) updateAttributes({ height: final });
      },
    )(event);
  };
  return (
    <NodeViewWrapper
      className="trameo-media trameo-pdf"
      data-selected={selected || undefined}
      contentEditable={false}
    >
      <div className="trameo-file-head">
        <FileText size={16} className="trameo-file-icon" />
        <span className="trameo-file-name">{name || "Document PDF"}</span>
        {size !== null && <span className="trameo-file-size">{formatSize(size)}</span>}
        <StatusBadge status={source.status} onRetry={source.retry} />
        {source.url && (
          <a
            className="trameo-media-tool"
            href={source.url}
            target="_blank"
            rel="noopener"
            aria-label={t("Open {{name}} in a new tab", { name })}
            title={t("Open in a new tab")}
          >
            <ExternalLink size={15} />
          </a>
        )}
        <DownloadLink href={source.downloadUrl} name={name} />
      </div>
      {!fileId ? (
        <Unavailable icon={<FileText size={18} />} name={name} missing />
      ) : available === "no" ? (
        <Unavailable
          icon={<FileText size={18} />}
          name={name}
          missing={false}
          onRetry={source.retry}
        />
      ) : available === "yes" && source.src ? (
        <iframe className="trameo-pdf-frame" src={source.src} title={name} style={{ height }} />
      ) : (
        <div className="trameo-pdf-frame" style={{ height }} aria-busy="true" />
      )}
      {editable && fileId && available === "yes" && (
        <span className="trameo-pdf-handle" aria-hidden onPointerDown={onHandle} />
      )}
    </NodeViewWrapper>
  );
}

// --- Fichier --------------------------------------------------------------------

function fileIcon(mime: string) {
  if (mime.startsWith("image/")) return FileImage;
  if (mime.startsWith("audio/")) return FileAudio;
  if (mime.startsWith("video/")) return FileVideo;
  if (/zip|compressed|tar|gzip|7z|rar/.test(mime)) return FileArchive;
  if (/sheet|excel|csv/.test(mime)) return FileSpreadsheet;
  if (mime.startsWith("text/") || /pdf|document|word|opendocument\.text|rtf/.test(mime)) {
    return FileText;
  }
  return FileIcon;
}

function FileCardView({ node, editor, selected }: NodeViewProps) {
  const fileId = fileIdOf(node.attrs);
  const source = useSource(editor, fileId);
  const available = useAvailable(source.src, source.onError, source.failed);
  const name = str(node.attrs.name) || t("File");
  const size = num(node.attrs.size);
  const Icon = fileIcon(str(node.attrs.mime));
  return (
    <NodeViewWrapper
      className="trameo-media trameo-file"
      data-selected={selected || undefined}
      contentEditable={false}
    >
      <div className="trameo-file-head">
        <Icon size={18} className="trameo-file-icon" />
        {fileId && available === "yes" && source.downloadUrl ? (
          <a className="trameo-file-name" href={source.downloadUrl} download={name}>
            {name}
          </a>
        ) : (
          <span className="trameo-file-name">{name}</span>
        )}
        {size !== null && <span className="trameo-file-size">{formatSize(size)}</span>}
        {!fileId && <span className="trameo-media-status">{t("Missing file")}</span>}
        {fileId && available === "no" && (
          <span className="trameo-media-status">
            {t("Not yet uploaded by its device")}
            <button type="button" onClick={source.retry} className="trameo-media-link">
              {t("Retry")}
            </button>
          </span>
        )}
        <StatusBadge status={source.status} onRetry={source.retry} />
        {available === "yes" && <DownloadLink href={source.downloadUrl} name={name} />}
      </div>
    </NodeViewWrapper>
  );
}

// --- Nodes ----------------------------------------------------------------------

function exitCaption(name: string) {
  return ({ editor }: { editor: Editor }) => {
    const { $from } = editor.state.selection;
    if ($from.parent.type.name !== name) return false;
    const after = $from.after();
    return editor
      .chain()
      .insertContentAt(after, { type: "paragraph" })
      .setTextSelection(after + 1)
      .scrollIntoView()
      .run();
  };
}

function selectFromCaption(name: string) {
  return ({ editor }: { editor: Editor }) => {
    const { $from, empty } = editor.state.selection;
    if (!empty || $from.parent.type.name !== name || $from.parentOffset !== 0) return false;
    return editor.commands.setNodeSelection($from.before());
  };
}

function captionedNode(
  name: "image" | "video" | "audio",
  view: (props: NodeViewProps) => ReactNode,
  extra: Record<string, AttrSpec> = {},
) {
  return Node.create({
    name,
    group: "block",
    content: "inline*",
    isolating: true,
    draggable: true,
    selectable: true,
    addAttributes() {
      return { ...fileAttributes(), ...extra };
    },
    parseHTML() {
      return [{ tag: `figure[data-type="${name}"]`, contentElement: "figcaption" }];
    },
    renderHTML({ HTMLAttributes }) {
      return ["figure", mergeAttributes({ "data-type": name }, HTMLAttributes), ["figcaption", 0]];
    },
    addNodeView() {
      return ReactNodeViewRenderer(view);
    },
    // Caption: Enter leaves it (instead of splitting the block in two); Backspace at the
    // start selects the block, which a second Backspace deletes.
    addKeyboardShortcuts() {
      return { Enter: exitCaption(name), Backspace: selectFromCaption(name) };
    },
  });
}

function atomNode(
  name: "pdf" | "file",
  view: (props: NodeViewProps) => ReactNode,
  extra: Record<string, AttrSpec> = {},
) {
  return Node.create({
    name,
    group: "block",
    atom: true,
    draggable: true,
    selectable: true,
    addAttributes() {
      return { ...fileAttributes(), ...extra };
    },
    parseHTML() {
      return [{ tag: `div[data-type="${name}"]` }];
    },
    renderHTML({ HTMLAttributes }) {
      return ["div", mergeAttributes({ "data-type": name }, HTMLAttributes)];
    },
    addNodeView() {
      return ReactNodeViewRenderer(view);
    },
  });
}

export const ImageNode = captionedNode("image", ImageView, {
  alt: dataAttr("alt", "alt", parseText),
  width: dataAttr("width", "width", parseNumber),
  align: dataAttr("align", "align", (raw) => alignOf(raw)),
  naturalWidth: dataAttr("naturalWidth", "natural-width", parseNumber),
  naturalHeight: dataAttr("naturalHeight", "natural-height", parseNumber),
});
export const VideoNode = captionedNode("video", PlayerView);
export const AudioNode = captionedNode("audio", PlayerView);
export const PdfNode = atomNode("pdf", PdfView, {
  height: dataAttr("height", "height", parseNumber),
});
export const FileNode = atomNode("file", FileCardView);

// --- Insertion ------------------------------------------------------------------

/** Inserts one block per file (at `at`, or at the selection). False when uploads are impossible. */
export function insertFiles(editor: Editor, files: readonly File[], at?: number): boolean {
  const host = fileHostOf(editor);
  if (!host?.canUpload || files.length === 0) return false;
  const nodes = [];
  for (const file of files) {
    try {
      const record = host.add(file);
      nodes.push({ type: mediaKindOf(record.mime), attrs: { ...record } });
    } catch (error) {
      host.report(error instanceof Error ? error.message : String(error));
    }
  }
  if (nodes.length === 0) return true;
  if (at !== undefined) return editor.chain().focus().insertContentAt(at, nodes).run();
  // The caret moves into a paragraph after the blocks: the next keystroke does not replace
  // a block left selected.
  return editor
    .chain()
    .focus()
    .insertContent([...nodes, { type: "paragraph" }])
    .run();
}

/** Opens the system's file picker. */
export function pickFiles(accept: string, multiple = true): Promise<File[]> {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = accept;
    input.multiple = multiple;
    input.hidden = true;
    const done = (files: File[]) => {
      input.remove();
      resolve(files);
    };
    input.addEventListener("change", () => done([...(input.files ?? [])]), { once: true });
    input.addEventListener("cancel", () => done([]), { once: true });
    document.body.append(input);
    input.click();
  });
}

const filesKey = new PluginKey("trameoFileDrop");

/**
 * Does the clipboard hold files, and not formatted content? A file manager often adds the
 * name or the path as plain text: it is ignored. A browser's "Copy image" adds HTML that
 * only holds this image: the image is taken.
 */
function pastedFilesOnly(data: DataTransfer | null, files: readonly File[]): boolean {
  const html = data?.getData("text/html") ?? "";
  if (!html) return true;
  if (!files.every((file) => file.type.startsWith("image/"))) return false;
  const parsed = new DOMParser().parseFromString(html, "text/html");
  return (parsed.body.textContent ?? "").trim() === "" && parsed.querySelector("img") !== null;
}

/** Pasting or dropping files into the page creates the matching blocks. */
export const FileDropPaste = Extension.create({
  name: "trameoFileDropPaste",
  addProseMirrorPlugins() {
    const editor = this.editor;
    return [
      new Plugin({
        key: filesKey,
        props: {
          handlePaste: (_view, event) => {
            const data = event.clipboardData;
            const files = [...(data?.files ?? [])];
            if (files.length === 0 || !pastedFilesOnly(data, files)) return false;
            return insertFiles(editor, files);
          },
          handleDrop: (view, event, _slice, moved) => {
            const files = [...(event.dataTransfer?.files ?? [])];
            if (moved || files.length === 0) return false;
            const found = view.posAtCoords({ left: event.clientX, top: event.clientY });
            let at: number | undefined;
            if (found) {
              const $pos = view.state.doc.resolve(found.pos);
              at = $pos.parent.isTextblock && $pos.depth > 0 ? $pos.after() : found.pos;
            }
            event.preventDefault();
            return insertFiles(editor, files, at);
          },
        },
      }),
    ];
  },
});

// --- Definitions ----------------------------------------------------------------

const canUpload = (editor: Editor) => fileHostOf(editor)?.canUpload ?? false;

function slash(
  id: MediaKind,
  title: string,
  description: string,
  keywords: string[],
  icon: IconComponent,
  accept: string,
) {
  return {
    id,
    command: id,
    title,
    description,
    keywords,
    icon,
    group: MEDIA,
    isAvailable: canUpload,
    run: (editor: Editor, range: { from: number; to: number }) => {
      editor.chain().focus().deleteRange(range).run();
      void pickFiles(accept).then((files) => insertFiles(editor, files));
    },
  };
}

export const imageBlock: BlockDefinition = {
  type: "image",
  version: 1,
  extensions: [ImageNode],
  toMarkdown: (node, ctx) => fileLink(node, ctx, true),
  plainText: (node, ctx) => fileText(node, ctx, "alt"),
  slash: [
    slash(
      "image",
      msg("Image"),
      msg("Upload an image"),
      [msg("image"), msg("photo"), msg("illustration"), msg("screenshot")],
      ImageIcon,
      [...IMAGE_TYPES].join(","),
    ),
  ],
};

export const videoBlock: BlockDefinition = {
  type: "video",
  version: 1,
  extensions: [VideoNode],
  toMarkdown: (node, ctx) => fileLink(node, ctx, false),
  plainText: (node, ctx) => fileText(node, ctx, "name"),
  slash: [
    slash(
      "video",
      msg("Video"),
      msg("Upload a video"),
      [msg("video"), msg("film")],
      Video,
      "video/*",
    ),
  ],
};

export const audioBlock: BlockDefinition = {
  type: "audio",
  version: 1,
  extensions: [AudioNode],
  toMarkdown: (node, ctx) => fileLink(node, ctx, false),
  plainText: (node, ctx) => fileText(node, ctx, "name"),
  slash: [
    slash(
      "audio",
      msg("Audio"),
      msg("Upload a recording"),
      [msg("sound"), "audio", msg("music"), msg("recording"), "podcast"],
      Music,
      "audio/*",
    ),
  ],
};

export const pdfBlock: BlockDefinition = {
  type: "pdf",
  version: 1,
  extensions: [PdfNode],
  toMarkdown: (node, ctx) => fileLink(node, ctx, false),
  plainText: (node, ctx) => fileText(node, ctx, "name"),
  slash: [
    slash(
      "pdf",
      "PDF",
      msg("Show a PDF document"),
      ["pdf", msg("document")],
      FileText,
      "application/pdf",
    ),
  ],
};

export const fileBlock: BlockDefinition = {
  type: "file",
  version: 1,
  extensions: [FileNode],
  toMarkdown: (node, ctx) => fileLink(node, ctx, false),
  plainText: (node, ctx) => fileText(node, ctx, "name"),
  slash: [
    slash(
      "file",
      msg("File"),
      msg("Attach a file to download"),
      [msg("file"), msg("attachment"), msg("attach")],
      Paperclip,
      "",
    ),
  ],
};

export const mediaBlocks: readonly BlockDefinition[] = [
  imageBlock,
  videoBlock,
  audioBlock,
  pdfBlock,
  fileBlock,
];
