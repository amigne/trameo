/**
 * Files property values (#24): workspace files (uploaded, pasted or dropped, offline first
 * through the file queue of ADR 0008) and external links, in order. Images show as
 * thumbnails, other files as chips; a click opens the file.
 */
import { type FileHost, IconFilesProvider } from "@trameo/editor";
import { Popover, PopoverContent, PopoverTrigger } from "@trameo/ui";
import {
  type FileValue,
  isImageFile,
  MAX_FILE_NAME,
  MAX_MULTI,
  type PropertyRecord,
  type PropertyValue,
} from "@trameo/workspace";
import { ArrowDown, ArrowUp, ExternalLink, Paperclip, Trash2, Upload } from "lucide-react";
import {
  type ClipboardEvent,
  type DragEvent,
  type ReactNode,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { useInstance } from "./api.ts";
import { useFileHost } from "./files.ts";
import { t } from "./i18n.ts";
import { shownMessage } from "./shown-error.ts";
import { useWorkspace } from "./workspace.tsx";

const noop = () => {};
const remote = { state: "remote" } as const;

/** File host of the current workspace; uploads only when `editable`. */
function useWorkspaceFiles(editable: boolean): FileHost | null {
  const workspace = useWorkspace();
  const instance = useInstance();
  return useFileHost(
    workspace.info?.id ?? null,
    editable && workspace.canWrite,
    instance.data?.max_upload_bytes ?? null,
  );
}

/** Files of the current workspace for image icons (#22), wherever they are drawn. */
export function WorkspaceIcons({ children }: { children: ReactNode }) {
  return <IconFilesProvider value={useWorkspaceFiles(true)}>{children}</IconFilesProvider>;
}

/** Address of an item, following the upload of a new file. */
function useFileSrc(files: FileHost | null, item: FileValue | undefined): string | null {
  const fileId = item?.fileId ?? null;
  useSyncExternalStore(
    (listener) => (files && fileId ? files.subscribe(fileId, listener) : noop),
    () => (files && fileId ? files.status(fileId) : remote),
  );
  if (!item) return null;
  if (item.url) return item.url;
  return files && fileId ? files.url(fileId) : null;
}

function FileChip({ item, files }: { item: FileValue; files: FileHost | null }) {
  const src = useFileSrc(files, item);
  const body = isImageFile(item) ? (
    <img
      src={src ?? undefined}
      alt={item.name}
      title={item.name}
      className="h-6 max-w-16 rounded object-cover"
      loading="lazy"
    />
  ) : (
    <span className="inline-flex h-6 max-w-48 items-center gap-1 rounded-md bg-bg-subtle px-1.5 text-[12px]">
      {item.url ? (
        <ExternalLink className="size-3 shrink-0" />
      ) : (
        <Paperclip className="size-3 shrink-0" />
      )}
      <span className="truncate">{item.name}</span>
    </span>
  );
  if (!src) return body;
  return (
    <a
      href={src}
      target="_blank"
      rel="noopener noreferrer"
      data-file={item.name}
      onClick={(event) => event.stopPropagation()}
      className="inline-flex rounded hover:opacity-80"
    >
      {body}
    </a>
  );
}

/** Files shown read-only, compact (cells, cards). */
export function FilesDisplay({ items }: { items: readonly FileValue[] }) {
  const files = useWorkspaceFiles(false);
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      {items.map((item) => (
        <FileChip key={item.fileId ?? item.url} item={item} files={files} />
      ))}
    </span>
  );
}

export function FilesValue({
  property,
  items,
  editable,
  onChange,
}: {
  property: PropertyRecord;
  items: readonly FileValue[];
  editable: boolean;
  onChange: (value: PropertyValue | undefined) => void;
}) {
  const files = useWorkspaceFiles(editable);
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const set = (next: readonly FileValue[]) => onChange(next.length ? next : undefined);
  const add = (list: Iterable<File>) => {
    if (!files?.canUpload) {
      setError(t("Cannot add a file here."));
      return;
    }
    const added: FileValue[] = [];
    try {
      for (const file of list) {
        if (items.length + added.length >= MAX_MULTI) break;
        const record = files.add(file);
        added.push({
          fileId: record.fileId,
          name: record.name.slice(0, MAX_FILE_NAME),
          ...(record.mime ? { type: record.mime } : {}),
        });
      }
      setError(null);
    } catch (e) {
      setError(shownMessage(e, t("File refused.")));
    }
    if (added.length) set([...items, ...added]);
  };
  const move = (index: number, by: number) => {
    const next = [...items];
    const [item] = next.splice(index, 1);
    if (!item) return;
    next.splice(index + by, 0, item);
    set(next);
  };
  if (!editable) {
    return (
      <div className="flex min-h-7 items-center px-1.5">
        <FilesDisplay items={items} />
      </div>
    );
  }
  return (
    <Popover onOpenChange={(open) => !open && setError(null)}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={t("{{name}}: {{value}}", {
            name: property.name,
            value: items.map((f) => f.name).join(", ") || t("empty"),
          })}
          className="flex min-h-7 w-full flex-wrap items-center gap-1 rounded-md px-1.5 py-0.5 text-left hover:bg-bg-hover"
        >
          {items.length ? (
            <FilesDisplay items={items} />
          ) : (
            <span className="text-fg-faint">{t("Empty")}</span>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent className="w-80">
        {/* biome-ignore lint/a11y/noStaticElementInteractions: paste and drop of files */}
        <div
          className="flex flex-col gap-2"
          onPaste={(event: ClipboardEvent) => {
            if (event.clipboardData.files.length === 0) return;
            event.preventDefault();
            add(event.clipboardData.files);
          }}
          onDragOver={(event: DragEvent) => event.preventDefault()}
          onDrop={(event: DragEvent) => {
            event.preventDefault();
            add(event.dataTransfer.files);
          }}
        >
          <ul aria-label={t("Files")} className="flex max-h-72 flex-col gap-1 overflow-y-auto">
            {items.map((item, index) => (
              <li key={item.fileId ?? item.url} className="flex items-center gap-1">
                <FileChip item={item} files={files} />
                <input
                  aria-label={t("Name of {{name}}", { name: item.name })}
                  defaultValue={item.name}
                  maxLength={MAX_FILE_NAME}
                  className="h-7 min-w-0 flex-1 rounded-md border border-transparent bg-transparent px-1.5 outline-none hover:bg-bg-hover focus:border-accent focus:bg-bg"
                  onKeyDown={(event) => {
                    if (event.key === "Enter") event.currentTarget.blur();
                  }}
                  onBlur={(event) => {
                    const name = event.target.value.trim();
                    if (name && name !== item.name) {
                      set(items.map((f, i) => (i === index ? { ...f, name } : f)));
                    }
                  }}
                />
                <button
                  type="button"
                  aria-label={t("Move {{name}} up", { name: item.name })}
                  disabled={index === 0}
                  className="grid size-6 place-items-center rounded text-fg-muted hover:bg-bg-hover disabled:opacity-30"
                  onClick={() => move(index, -1)}
                >
                  <ArrowUp className="size-3.5" />
                </button>
                <button
                  type="button"
                  aria-label={t("Move {{name}} down", { name: item.name })}
                  disabled={index === items.length - 1}
                  className="grid size-6 place-items-center rounded text-fg-muted hover:bg-bg-hover disabled:opacity-30"
                  onClick={() => move(index, 1)}
                >
                  <ArrowDown className="size-3.5" />
                </button>
                <button
                  type="button"
                  aria-label={t("Remove {{name}}", { name: item.name })}
                  className="grid size-6 place-items-center rounded text-fg-muted hover:bg-bg-hover hover:text-danger"
                  onClick={() => set(items.filter((_, i) => i !== index))}
                >
                  <Trash2 className="size-3.5" />
                </button>
              </li>
            ))}
          </ul>
          <button
            type="button"
            disabled={!files?.canUpload || items.length >= MAX_MULTI}
            className="flex h-8 items-center justify-center gap-1.5 rounded-md border border-dashed border-border text-fg-muted hover:bg-bg-hover hover:text-fg disabled:opacity-50"
            onClick={() => input.current?.click()}
          >
            <Upload className="size-3.5" />
            {t("Add files")}
          </button>
          <p className="text-center text-[12px] text-fg-faint">
            {t("or paste them, or drop them here.")}
          </p>
          <input
            ref={input}
            type="file"
            multiple
            hidden
            aria-label={t("Choose files")}
            onChange={(event) => {
              add(event.target.files ?? []);
              event.target.value = "";
            }}
          />
          {error && <p className="text-[12px] text-danger">{error}</p>}
        </div>
      </PopoverContent>
    </Popover>
  );
}
