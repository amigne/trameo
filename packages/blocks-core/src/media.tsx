/**
 * Blocs médias (ADR 0008) : image, vidéo, son, PDF et fichier.
 *
 * Chaque bloc porte l'identifiant d'un fichier joint (`fileId`) et de quoi l'afficher sans
 * le serveur (nom, type, taille). L'image, la vidéo et le son ont une légende (contenu en
 * ligne). Les adresses et l'état d'envoi viennent du `FileHost` de l'éditeur.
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

const MEDIA = "Médias";

export type MediaKind = "image" | "video" | "audio" | "pdf" | "file";

/** Images que les navigateurs savent afficher ; les autres (TIFF, HEIC…) restent des fichiers. */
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

/** Bloc adapté à un type de fichier. */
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

// --- État d'un fichier ----------------------------------------------------------

const RETRY_DELAYS = [2_000, 5_000, 10_000, 20_000];

/** Adresse d'affichage, avec nouvel essai quand le fichier n'est pas encore sur le serveur. */
function useSource(editor: Editor, fileId: string | null) {
  const file = useFile(editor, fileId);
  const [failedFor, setFailedFor] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const failed = file.url !== null && failedFor === file.url;
  // Pas encore envoyé depuis l'appareil d'origine (souvent : l'envoi est en cours) : on
  // réessaie vite d'abord, puis toutes les 20 secondes.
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
 * Pour les blocs sans élément qui signale l'échec (PDF, fichier) : vérifie que le serveur a
 * le fichier en demandant son premier octet, avant de l'afficher dans un cadre.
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
      ? `Envoi… ${Math.round(status.progress * 100)} %`
      : "En attente du réseau · gardé sur cet appareil";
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
          Réessayer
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
          <>Fichier absent{name ? ` : ${name}` : ""}.</>
        ) : (
          <>
            {name ? <strong>{name}</strong> : "Ce fichier"} n'est pas encore disponible : il
            apparaîtra quand l'appareil où il a été ajouté l'aura envoyé.
          </>
        )}
      </span>
      {onRetry && (
        <button type="button" onClick={onRetry} className="trameo-media-link">
          <RotateCw size={14} /> Réessayer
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
      aria-label={`Télécharger ${name}`}
      title="Télécharger"
    >
      <Download size={15} />
    </a>
  );
}

/** Glisser une poignée : `onMove` reçoit le déplacement depuis le début du geste. */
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
        // Sans largeur choisie, une petite image garde sa taille au lieu d'être étirée.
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
                    ? "Aligner à gauche"
                    : value === "center"
                      ? "Centrer"
                      : "Aligner à droite";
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
                label="Texte alternatif"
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
            // biome-ignore lint/a11y/noAutofocus: ouvert à la demande, on y tape aussitôt
            autoFocus
            value={alt}
            placeholder="Décrire l'image pour qui ne la voit pas"
            aria-label="Texte alternatif de l'image"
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

// --- Vidéo et son -----------------------------------------------------------------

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
            // biome-ignore lint/a11y/useMediaCaption: sous-titres non gérés pour l'instant
            <video src={source.src} controls preload="metadata" onError={source.onError} />
          ) : (
            <>
              <span className="trameo-player-name">
                <Icon size={15} /> {name}
              </span>
              {/* biome-ignore lint/a11y/useMediaCaption: enregistrement sonore sans texte */}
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
            aria-label={`Ouvrir ${name} dans un nouvel onglet`}
            title="Ouvrir dans un nouvel onglet"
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
  const name = str(node.attrs.name) || "Fichier";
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
        {!fileId && <span className="trameo-media-status">Fichier absent</span>}
        {fileId && available === "no" && (
          <span className="trameo-media-status">
            Pas encore envoyé par son appareil
            <button type="button" onClick={source.retry} className="trameo-media-link">
              Réessayer
            </button>
          </span>
        )}
        <StatusBadge status={source.status} onRetry={source.retry} />
        {available === "yes" && <DownloadLink href={source.downloadUrl} name={name} />}
      </div>
    </NodeViewWrapper>
  );
}

// --- Nœuds ----------------------------------------------------------------------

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
    // Légende : Entrée en sort (au lieu de couper le bloc en deux) ; Retour arrière au début
    // sélectionne le bloc, qu'un second Retour arrière supprime.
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

/** Insère un bloc par fichier (à `at`, ou à la sélection). Faux sans envoi possible. */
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
  // Le curseur passe dans un paragraphe après les blocs : la frappe suivante ne remplace pas
  // un bloc resté sélectionné.
  return editor
    .chain()
    .focus()
    .insertContent([...nodes, { type: "paragraph" }])
    .run();
}

/** Ouvre le sélecteur de fichiers du système. */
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
 * Le presse-papiers contient-il des fichiers, et pas du contenu mis en forme ? Un gestionnaire
 * de fichiers ajoute souvent le nom ou le chemin en texte brut : on l'ignore. « Copier
 * l'image » d'un navigateur ajoute un HTML qui ne contient que cette image : on prend l'image.
 */
function pastedFilesOnly(data: DataTransfer | null, files: readonly File[]): boolean {
  const html = data?.getData("text/html") ?? "";
  if (!html) return true;
  if (!files.every((file) => file.type.startsWith("image/"))) return false;
  const parsed = new DOMParser().parseFromString(html, "text/html");
  return (parsed.body.textContent ?? "").trim() === "" && parsed.querySelector("img") !== null;
}

/** Coller ou déposer des fichiers dans la page crée les blocs adaptés. */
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

// --- Définitions ----------------------------------------------------------------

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
      "Image",
      "Envoyer une image",
      ["image", "photo", "illustration", "capture"],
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
    slash("video", "Vidéo", "Envoyer une vidéo", ["vidéo", "film", "video"], Video, "video/*"),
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
      "Audio",
      "Envoyer un enregistrement",
      ["son", "audio", "musique", "enregistrement", "podcast"],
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
      "Afficher un document PDF",
      ["pdf", "document"],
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
      "Fichier",
      "Joindre un fichier à télécharger",
      ["fichier", "pièce jointe", "joindre", "file", "attachment"],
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
