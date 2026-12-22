/**
 * Page cover (#15): an image across the top of a page, stored in the page entry of the
 * root document like its icon.
 *
 *   cover  { fileId, name, position } | { url, position } | { gallery, position }
 *
 * One key replaced as a whole (repositioning rewrites it). `fileId` follows the file
 * convention of ADR 0008 (the server counts it as a reference); `url` is an external
 * `https` image; `gallery` a cover shipped with Trameo (#29), served by the server. A value
 * that does not fit (newer or buggy client) reads as no cover.
 */
import type * as Y from "yjs";
import { PAGE_ID_PATTERN, pagesOf } from "./schema.ts";

export const COVER = "cover";
const MAX_COVER_URL = 2000;
const MAX_COVER_NAME = 255;
/** Name of a gallery cover (#29). */
const GALLERY_NAME = /^[a-z0-9-]{1,64}$/;
/** Default visible part: the middle of the image. */
export const DEFAULT_COVER_POSITION = 50;

export interface PageCover {
  /** Workspace file (ADR 0008), or null for an external image. */
  readonly fileId: string | null;
  /** File name, for exports. */
  readonly name: string | null;
  /** External `https` image, or null for a file. */
  readonly url: string | null;
  /** Cover shipped with Trameo (#29), or null. */
  readonly gallery?: string | null;
  /** Vertical part shown: 0 the top of the image, 100 the bottom. */
  readonly position: number;
}

function clampPosition(value: unknown): number {
  if (typeof value !== "number" || !Number.isFinite(value)) return DEFAULT_COVER_POSITION;
  return Math.round(Math.min(100, Math.max(0, value)) * 10) / 10;
}

/** True for an absolute `https` address (external covers). */
export function isCoverUrl(value: unknown): value is string {
  if (typeof value !== "string" || value.length > MAX_COVER_URL) return false;
  try {
    return new URL(value).protocol === "https:";
  } catch {
    return false;
  }
}

/** The cover written in a page entry, or null (absent or invalid). */
export function readCover(raw: unknown): PageCover | null {
  if (typeof raw !== "object" || raw === null || Array.isArray(raw)) return null;
  const value = raw as Record<string, unknown>;
  const position = clampPosition(value.position);
  if (typeof value.fileId === "string" && PAGE_ID_PATTERN.test(value.fileId)) {
    const name = typeof value.name === "string" ? value.name.slice(0, MAX_COVER_NAME) : null;
    return { fileId: value.fileId, name, url: null, position };
  }
  if (isCoverUrl(value.url)) return { fileId: null, name: null, url: value.url, position };
  if (typeof value.gallery === "string" && GALLERY_NAME.test(value.gallery)) {
    return { fileId: null, name: null, url: null, gallery: value.gallery, position };
  }
  return null;
}

/** What is written for a cover (only the fields of its kind). */
function stored(cover: PageCover): Record<string, unknown> {
  const position = clampPosition(cover.position);
  if (cover.fileId) {
    return { fileId: cover.fileId, name: cover.name ?? "", position };
  }
  if (cover.url && isCoverUrl(cover.url)) return { url: cover.url, position };
  if (cover.gallery && GALLERY_NAME.test(cover.gallery))
    return { gallery: cover.gallery, position };
  throw new Error("cover without a file, an https address or a gallery name");
}

/** Sets (or removes, with null) the cover of a page. */
export function setCover(doc: Y.Doc, pageId: string, cover: PageCover | null): void {
  doc.transact(() => {
    const entry = pagesOf(doc).get(pageId);
    if (!entry) return;
    if (cover === null) entry.delete(COVER);
    else entry.set(COVER, stored(cover));
  });
}

/** Moves the visible part of the cover (no-op without a cover). */
export function setCoverPosition(doc: Y.Doc, pageId: string, position: number): void {
  doc.transact(() => {
    const entry = pagesOf(doc).get(pageId);
    const cover = readCover(entry?.get(COVER));
    if (!entry || !cover) return;
    entry.set(COVER, stored({ ...cover, position }));
  });
}
