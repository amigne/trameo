/**
 * Attached files in the application (ADR 0008): an upload queue that survives offline.
 *
 * An added file is kept in IndexedDB (`trameo:<account>:fichiers`) until the server has
 * received it, and shown from that copy. Uploads go one by one, resume when the network
 * comes back and on reload. Uploads can be replayed on the server: two tabs uploading the
 * same file make no duplicate.
 */
import type { FileHost, FileRecord, FileStatus } from "@trameo/editor";
import { useMemo, useRef } from "react";
import { t } from "./i18n.ts";
import { notify } from "./toasts.tsx";

interface Pending {
  id: string;
  workspaceId: string;
  name: string;
  mime: string;
  size: number;
  blob: Blob;
  createdAt: number;
  error?: string | undefined;
}

const STORE = "pending";
const REMOTE: FileStatus = { state: "remote" };

function request<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

/**
 * Opens the queue's database. The connection closes as soon as another tab deletes or
 * upgrades the database (sign-out): kept open, it would hold that deletion pending, and
 * every later request on the database would wait behind it (#171).
 */
function openDb(name: string, onClose?: () => void): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(name, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE, { keyPath: "id" });
    req.onsuccess = () => {
      const db = req.result;
      db.onversionchange = () => {
        db.close();
        onClose?.();
      };
      resolve(db);
    };
    req.onerror = () => reject(req.error);
  });
}

/** Longest wait for the queue's database before an account starts (ADR 0019 check). */
const PENDING_NAMES_TIMEOUT_MS = 3000;

/** Result of an upload: `retry` for a passing error (network, server). */
type Outcome = { kind: "done" } | { kind: "error"; message: string } | { kind: "retry" | "auth" };

function upload(item: Pending, onProgress: (ratio: number) => void): Promise<Outcome> {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    const name = encodeURIComponent(item.name);
    xhr.open("PUT", `/api/v1/workspaces/${item.workspaceId}/files/${item.id}?name=${name}`);
    xhr.setRequestHeader("Content-Type", item.mime || "application/octet-stream");
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total);
    };
    xhr.onerror = xhr.ontimeout = () => resolve({ kind: "retry" });
    xhr.onload = () => {
      const status = xhr.status;
      if (status === 200 || status === 201) resolve({ kind: "done" });
      else if (status === 401) resolve({ kind: "auth" });
      else if (status === 413) {
        resolve({ kind: "error", message: t("File too large for this server.") });
      } else if (status === 409) {
        resolve({ kind: "error", message: t("Another file already has this identifier.") });
      } else if (status === 403 || status === 404) {
        resolve({
          kind: "error",
          message: t("You can no longer add files to this workspace."),
        });
      } else resolve({ kind: "retry" });
    };
    xhr.send(item.blob);
  });
}

function sleep(ms: number, signal: { stopped: boolean; wake?: () => void }): Promise<void> {
  return new Promise((resolve) => {
    const timer = window.setTimeout(resolve, ms);
    signal.wake = () => {
      window.clearTimeout(timer);
      resolve();
    };
  });
}

/**
 * UUID v4. `crypto.randomUUID` only exists in a secure context (HTTPS or localhost): an
 * instance served over HTTP on the local network must still be able to attach files.
 */
export function newFileId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = ((bytes[6] ?? 0) & 0x0f) | 0x40;
  bytes[8] = ((bytes[8] ?? 0) & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function serverUrl(fileId: string, download = false): string {
  return `/api/v1/files/${fileId}${download ? "?download=true" : ""}`;
}

export class FileQueue {
  readonly #dbName: string;
  #db: Promise<IDBDatabase> | null = null;
  readonly #pending = new Map<string, Pending>();
  /** Local copies (uploaded or not), shown without going back to the server. */
  readonly #urls = new Map<string, string>();
  readonly #status = new Map<string, FileStatus>();
  readonly #listeners = new Map<string, Set<() => void>>();
  #running = false;
  /** Nothing is sent before `resume()`: the restore generation is checked first (ADR 0019). */
  #held = true;
  readonly #signal: { stopped: boolean; wake?: () => void } = { stopped: false };
  #online = typeof navigator === "undefined" ? true : navigator.onLine;
  readonly #onOnline = () => this.#setOnline(true);
  readonly #onOffline = () => this.#setOnline(false);

  constructor(account: string) {
    this.#dbName = `trameo:${account}:fichiers`;
    window.addEventListener("online", this.#onOnline);
    window.addEventListener("offline", this.#onOffline);
    void this.#load();
  }

  #open(): Promise<IDBDatabase> {
    if (!this.#db) {
      const opening = openDb(this.#dbName, () => {
        if (this.#db === opening) this.#db = null;
      });
      this.#db = opening;
    }
    return this.#db;
  }

  async #store<T>(mode: IDBTransactionMode, run: (store: IDBObjectStore) => IDBRequest<T>) {
    const db = await this.#open();
    return request(run(db.transaction(STORE, mode).objectStore(STORE)));
  }

  async #load(): Promise<void> {
    try {
      const items = (await this.#store("readonly", (s) => s.getAll())) as Pending[];
      for (const item of items) {
        if (this.#pending.has(item.id)) continue;
        this.#pending.set(item.id, item);
        this.#urls.set(item.id, URL.createObjectURL(item.blob));
        this.#update(item.id);
      }
    } catch (error) {
      console.warn("unreadable pending files", error);
    }
    this.#kick();
  }

  #setOnline(online: boolean): void {
    this.#online = online;
    for (const id of this.#pending.keys()) this.#update(id);
    if (online) {
      this.#signal.wake?.();
      this.#kick();
    }
  }

  #update(id: string, progress = 0): void {
    const item = this.#pending.get(id);
    const next: FileStatus = !item
      ? REMOTE
      : item.error
        ? { state: "error", message: item.error }
        : { state: "local", progress, online: this.#online };
    this.#status.set(id, next);
    for (const listener of this.#listeners.get(id) ?? []) listener();
  }

  add(workspaceId: string, file: File, maxSize: number | null): FileRecord {
    if (maxSize !== null && file.size > maxSize) {
      throw new Error(
        t("“{{name}}” is too large: {{size}} MB at most.", {
          name: file.name,
          size: Math.floor(maxSize / 1024 / 1024),
        }),
      );
    }
    const item: Pending = {
      id: newFileId(),
      workspaceId,
      name: file.name || t("file"),
      mime: file.type || "application/octet-stream",
      size: file.size,
      blob: file,
      createdAt: Date.now(),
    };
    this.#pending.set(item.id, item);
    this.#urls.set(item.id, URL.createObjectURL(file));
    this.#update(item.id);
    void this.#store("readwrite", (s) => s.put(item))
      .catch((error) => console.warn("local copy of the file impossible", error))
      .finally(() => this.#kick());
    return { fileId: item.id, name: item.name, mime: item.mime, size: item.size };
  }

  url(fileId: string, download = false): string {
    return this.#urls.get(fileId) ?? serverUrl(fileId, download);
  }

  status(fileId: string): FileStatus {
    return this.#status.get(fileId) ?? REMOTE;
  }

  subscribe(fileId: string, listener: () => void): () => void {
    let set = this.#listeners.get(fileId);
    if (!set) {
      set = new Set();
      this.#listeners.set(fileId, set);
    }
    set.add(listener);
    return () => {
      set.delete(listener);
      if (set.size === 0) this.#listeners.delete(fileId);
    };
  }

  retry(fileId: string): void {
    const item = this.#pending.get(fileId);
    if (!item?.error) return;
    item.error = undefined;
    void this.#store("readwrite", (s) => s.put(item)).catch(() => undefined);
    this.#update(fileId);
    this.#kick();
  }

  /** Uploads the waiting files, one by one, as long as the network allows. */
  #kick(): void {
    if (this.#held) return;
    if (this.#running || this.#signal.stopped) return;
    this.#running = true;
    void this.#drain().finally(() => {
      this.#running = false;
    });
  }

  async #drain(): Promise<void> {
    let failures = 0;
    while (!this.#signal.stopped) {
      const next = [...this.#pending.values()]
        .filter((item) => !item.error)
        .sort((a, b) => a.createdAt - b.createdAt)[0];
      if (!next || !this.#online) return;
      const outcome = await upload(next, (ratio) => this.#update(next.id, ratio));
      if (this.#signal.stopped) return;
      if (outcome.kind === "done") {
        failures = 0;
        this.#pending.delete(next.id);
        await this.#store("readwrite", (s) => s.delete(next.id)).catch(() => undefined);
        this.#update(next.id);
      } else if (outcome.kind === "error") {
        next.error = outcome.message;
        await this.#store("readwrite", (s) => s.put(next)).catch(() => undefined);
        this.#update(next.id);
      } else if (outcome.kind === "auth") {
        // Session expired: signing in again will restart the upload.
        this.#update(next.id);
        return;
      } else {
        failures += 1;
        this.#update(next.id);
        await sleep(Math.min(1000 * 2 ** failures, 60_000), this.#signal);
      }
    }
  }

  /** Restarts the uploads if they are stopped (after a reconnection, for example). */
  resume(): void {
    this.#held = false;
    this.#kick();
  }

  destroy(): void {
    this.#signal.stopped = true;
    this.#signal.wake?.();
    window.removeEventListener("online", this.#onOnline);
    window.removeEventListener("offline", this.#onOffline);
    for (const url of this.#urls.values()) URL.revokeObjectURL(url);
    this.#urls.clear();
    void this.#db?.then((db) => db.close());
  }
}

let queue: FileQueue | null = null;
let account: string | null = null;

export function startFiles(accountId: string): FileQueue {
  if (queue && account === accountId) return queue;
  queue?.destroy();
  account = accountId;
  queue = new FileQueue(accountId);
  return queue;
}

/**
 * Names of the files an account still has to send (ADR 0019: listed before a reset). An
 * empty list when the database cannot be read in time: a deletion left pending by another
 * tab must not keep the account from starting (#171).
 */
export async function pendingFileNames(
  accountId: string,
  timeout = PENDING_NAMES_TIMEOUT_MS,
): Promise<string[]> {
  const name = `trameo:${accountId}:fichiers`;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<string[]>((resolve) => {
    timer = setTimeout(() => resolve([]), timeout);
  });
  try {
    return await Promise.race([readNames(name), late]);
  } finally {
    clearTimeout(timer);
  }
}

async function readNames(name: string): Promise<string[]> {
  try {
    const known = await indexedDB.databases?.();
    if (known && !known.some((db) => db.name === name)) return [];
    const db = await openDb(name);
    try {
      const items = await request(
        db.transaction(STORE, "readonly").objectStore(STORE).getAll() as IDBRequest<Pending[]>,
      );
      return items.map((item) => item.name);
    } finally {
      db.close();
    }
  } catch {
    return [];
  }
}

export function stopFiles(): void {
  queue?.destroy();
  queue = null;
  account = null;
}

/**
 * The files host of an editor, for a workspace. It stays the same object when the maximum
 * size arrives from the server or rights change: a new host would create the editor again.
 */
export function useFileHost(
  workspaceId: string | null,
  canUpload: boolean,
  maxSize: number | null,
): FileHost | null {
  const live = useRef({ canUpload, maxSize });
  live.current = { canUpload, maxSize };
  return useMemo(() => {
    const current = queue;
    if (!current || !workspaceId) return null;
    return {
      get canUpload() {
        return live.current.canUpload;
      },
      get maxSize() {
        return live.current.maxSize;
      },
      add: (file) => current.add(workspaceId, file, live.current.maxSize),
      url: (fileId, options) => current.url(fileId, options?.download ?? false),
      status: (fileId) => current.status(fileId),
      subscribe: (fileId, listener) => current.subscribe(fileId, listener),
      retry: (fileId) => current.retry(fileId),
      report: (message) => notify(message, "error"),
    } satisfies FileHost;
  }, [workspaceId]);
}
