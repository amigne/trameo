/**
 * The native clients (#91, ADR 0041). The application ships this web app and serves it
 * itself; it relays `/api/` to the server the person chose, with the personal access token
 * of the device, so the rest of the web app works as in a browser. The page asks the
 * application about the connection at `/native/…`; sync goes straight to the server, with a
 * single-use ticket.
 */
import { api } from "./api.ts";

declare global {
  interface Window {
    /** Set by the native application before the page loads. `build` is the ISO date the
     * client was built, absent in a development build (#757). */
    __TRAMEO_NATIVE__?: { platform: string; version?: string; build?: string };
  }
}

/** The native application around the page, if any. */
export const native = typeof window === "undefined" ? null : (window.__TRAMEO_NATIVE__ ?? null);

/** Address of the server the application is connected to, e.g. `https://notes.example.org`. */
let server: string | null = null;

interface NativeState {
  server: string | null;
}

/** Reads the connection of the application, before the first render. */
export async function loadNative(): Promise<void> {
  if (!native) return;
  try {
    const response = await fetch("/native/state");
    server = ((await response.json()) as NativeState).server;
  } catch {
    server = null;
  }
}

export function nativeServer(): string | null {
  return server;
}

/** Where pages and invitations live for other people: the server, not the application. */
export function publicOrigin(): string {
  return server ?? location.origin;
}

/**
 * The origin of a server typed by a person: `notes.example.org` → `https://notes.example.org`.
 * Null when it is not an address.
 */
export function serverOrigin(input: string): string | null {
  const value = input.trim();
  if (!value) return null;
  try {
    const url = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(value) ? value : `https://${value}`);
    if (url.protocol !== "https:" && url.protocol !== "http:") return null;
    return url.origin;
  } catch {
    return null;
  }
}

/** The sync WebSocket of the server. */
export function nativeSyncUrl(origin: string): string {
  return `${origin.replace(/^http/, "ws")}/sync`;
}

/**
 * Signs the device in: the application asks the server for a token named after the device
 * and keeps it. The error, if any, is the server's (or `server_unreachable`,
 * `not_a_trameo_server`, `invalid_server`).
 */
export async function connectNative(
  address: string,
  email: string,
  password: string,
): Promise<{ error?: unknown }> {
  const origin = serverOrigin(address);
  if (!origin) return { error: { code: "invalid_server" } };
  const response = await fetch("/native/connect", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ server: origin, email, password }),
  });
  if (!response.ok) return { error: await response.json().catch(() => ({})) };
  server = ((await response.json()) as NativeState).server;
  return {};
}

/** Signs the device out: the application revokes its token (when the server answers) and forgets it. */
export async function disconnectNative(): Promise<void> {
  await fetch("/native/disconnect", { method: "POST" }).catch(() => undefined);
  server = null;
}

/**
 * Saves what an address of the server returns as a file: the application opens no new tab,
 * where a browser shows the text (the Markdown of a page).
 */
export async function saveFrom(path: string, name: string): Promise<void> {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** Whether an address is the content of an attached file, on the server or kept on the device. */
function isFileContent(href: string): boolean {
  const url = new URL(href, location.href);
  if (url.protocol === "blob:") return true;
  return url.origin === location.origin && url.pathname.startsWith("/api/v1/files/");
}

/**
 * The application opens no window: a link that shows a file in a new tab of a browser saves it
 * instead (#902). `data-file` is the name of the file. Returns how to stop.
 */
export function saveOpenedFiles(target: Document): () => void {
  const save = (event: MouseEvent) => {
    if (event.type === "auxclick" && event.button !== 1) return;
    const link =
      event.target instanceof Element ? event.target.closest<HTMLAnchorElement>("a[href]") : null;
    if (link?.target !== "_blank" || !isFileContent(link.href)) return;
    event.preventDefault();
    const copy = target.createElement("a");
    copy.href = link.href;
    copy.download = link.dataset.file ?? "";
    copy.click();
  };
  target.addEventListener("click", save, true);
  target.addEventListener("auxclick", save, true);
  return () => {
    target.removeEventListener("click", save, true);
    target.removeEventListener("auxclick", save, true);
  };
}

/** A ticket for the next sync connection; null once the token is refused. */
export async function syncTicket(): Promise<string | null> {
  const { data, response } = await api.POST("/api/v1/sync/ticket");
  if (response.status === 401) return null;
  if (!data) throw new Error(`sync ticket: ${response.status}`);
  return data.ticket;
}
