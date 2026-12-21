/**
 * Attached files in the editor (ADR 0008).
 *
 * The editor knows neither the API nor the browser's storage: the application gives it a
 * `FileHost`, which blocks read from the editor's storage (`fileHostOf`).
 *
 * A convention shared by all modules: a node (or mark) attribute named `fileId` refers to an
 * attached file. The server uses it for references and export. Mirror of
 * `server/src/trameo/blocks/files.py`.
 */

import { type Editor, Extension } from "@tiptap/core";
import { currentFormats, formatNumber } from "@trameo/i18n";
import { useSyncExternalStore } from "react";
import type { BlockNode } from "./contract.ts";
import { t } from "./i18n.ts";

export const FILE_ATTR = "fileId";
// The folder and default file names of exports stay French: existing archives use them (ADR 0027).
export const EXPORT_DIR = "fichiers";
// Characters replaced with "-" in the name of an exported file (same rule on the server).
// biome-ignore lint/suspicious/noControlCharactersInRegex: control characters targeted on purpose
const UNSAFE = /[\x00-\x20\x7f\\/:*?"<>|()[\]#%]/g;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** Path of an attached file in an export: `fichiers/<8 characters of the id>-<name>`. */
export function exportPath(fileId: string, name: string): string {
  const safe = name.replace(UNSAFE, "-") || "fichier";
  return `${EXPORT_DIR}/${fileId.slice(0, 8)}-${safe}`;
}

export function fileIdOf(attrs: Readonly<Record<string, unknown>> | undefined): string | null {
  const value = attrs?.[FILE_ATTR];
  return typeof value === "string" && UUID.test(value) ? value : null;
}

/** Ids of the attached files cited by a node and its descendants. */
export function collectFileIds(node: BlockNode): Set<string> {
  const found = new Set<string>();
  const stack: BlockNode[] = [node];
  while (stack.length) {
    const current = stack.pop() as BlockNode;
    const id = fileIdOf(current.attrs);
    if (id) found.add(id);
    for (const mark of current.marks ?? []) {
      const markId = fileIdOf(mark.attrs);
      if (markId) found.add(markId);
    }
    stack.push(...(current.content ?? []));
  }
  return found;
}

/** What blocks write into the document for an attached file. */
export interface FileRecord {
  readonly fileId: string;
  readonly name: string;
  readonly mime: string;
  readonly size: number;
}

export type FileStatus =
  /** Kept on this device, waiting for upload or uploading (progress from 0 to 1). */
  | { readonly state: "local"; readonly progress: number; readonly online: boolean }
  /** On the server (or assumed to be: uploaded from another device). */
  | { readonly state: "remote" }
  /** Upload refused for good. */
  | { readonly state: "error"; readonly message: string };

export interface FileHost {
  /** False when read-only: blocks do not offer to add a file. */
  readonly canUpload: boolean;
  /** Maximum size of a file, in bytes (null: unknown). */
  readonly maxSize: number | null;
  /**
   * Keeps the file on the device and starts its upload in the background. Returns what is
   * needed to write the block at once. Throws an `Error` with a readable message if the
   * file is refused.
   */
  add(file: File): FileRecord;
  /** Address to show: the local copy until the upload is over, then the server. */
  url(fileId: string, options?: { download?: boolean }): string;
  status(fileId: string): FileStatus;
  subscribe(fileId: string, listener: () => void): () => void;
  /** Retries a failed upload, or the reading of a file not available yet. */
  retry(fileId: string): void;
  /** Shows a message to the user (file refused, for example). */
  report(message: string): void;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoFiles: { host: FileHost | null };
  }
}

export const FileSupport = Extension.create<{ host: FileHost | null }>({
  name: "trameoFiles",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function fileHostOf(editor: Editor): FileHost | null {
  return editor.storage.trameoFiles?.host ?? null;
}

const NO_STATUS: FileStatus = { state: "remote" };
const noop = () => {};

export interface FileView {
  /** Address to show, or null without an attached file (or without a host). */
  url: string | null;
  downloadUrl: string | null;
  status: FileStatus;
}

/** State of an attached file, updated during its upload. */
export function useFile(editor: Editor, fileId: string | null): FileView {
  const host = fileHostOf(editor);
  const status = useSyncExternalStore(
    (listener) => (host && fileId ? host.subscribe(fileId, listener) : noop),
    () => (host && fileId ? host.status(fileId) : NO_STATUS),
  );
  // `status` changes when the local copy goes away: the address is read again on every render.
  if (!host || !fileId) return { url: null, downloadUrl: null, status };
  return {
    url: host.url(fileId),
    downloadUrl: host.url(fileId, { download: true }),
    status,
  };
}

/** Readable size: "12 bytes", "3.4 KB", "1.2 MB". */
export function formatSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return t("{{count}} bytes", { count: bytes });
  const units = [t("KB"), t("MB"), t("GB"), t("TB")];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const digits = value < 10 ? 1 : 0;
  return `${formatNumber(value, currentFormats(), { maximumFractionDigits: digits })} ${units[unit]}`;
}
