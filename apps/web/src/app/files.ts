/**
 * Fichiers joints côté application (ADR 0008) : file d'envoi qui survit au hors ligne.
 *
 * Un fichier ajouté est gardé dans IndexedDB (`trameo:<compte>:fichiers`) jusqu'à ce que le
 * serveur l'ait reçu, et affiché depuis cette copie. Les envois se font un par un, reprennent
 * au retour du réseau et au rechargement. L'envoi est rejouable côté serveur : deux onglets
 * qui envoient le même fichier ne font pas de doublon.
 */
import type { FileHost, FileRecord, FileStatus } from "@trameo/editor";
import { useMemo, useRef } from "react";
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

function openDb(name: string): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(name, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE, { keyPath: "id" });
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

/** Résultat d'un envoi : `retry` pour une erreur passagère (réseau, serveur). */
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
        resolve({ kind: "error", message: "Fichier trop volumineux pour ce serveur." });
      } else if (status === 409) {
        resolve({ kind: "error", message: "Un autre fichier porte déjà cet identifiant." });
      } else if (status === 403 || status === 404) {
        resolve({
          kind: "error",
          message: "Vous ne pouvez plus ajouter de fichiers dans cet espace.",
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
 * UUID v4. `crypto.randomUUID` n'existe que dans un contexte sécurisé (HTTPS ou localhost) :
 * une instance servie en HTTP sur le réseau local doit quand même pouvoir joindre des fichiers.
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
  /** Copies locales (envoyées ou non), affichées sans repasser par le serveur. */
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
    this.#db ??= openDb(this.#dbName);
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
      console.warn("fichiers en attente illisibles", error);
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
        `« ${file.name} » est trop volumineux : ${Math.floor(maxSize / 1024 / 1024)} Mo au plus.`,
      );
    }
    const item: Pending = {
      id: newFileId(),
      workspaceId,
      name: file.name || "fichier",
      mime: file.type || "application/octet-stream",
      size: file.size,
      blob: file,
      createdAt: Date.now(),
    };
    this.#pending.set(item.id, item);
    this.#urls.set(item.id, URL.createObjectURL(file));
    this.#update(item.id);
    void this.#store("readwrite", (s) => s.put(item))
      .catch((error) => console.warn("copie locale du fichier impossible", error))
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

  /** Envoie les fichiers en attente, un par un, tant que le réseau le permet. */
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
        // Session expirée : la reconnexion relancera l'envoi.
        this.#update(next.id);
        return;
      } else {
        failures += 1;
        this.#update(next.id);
        await sleep(Math.min(1000 * 2 ** failures, 60_000), this.#signal);
      }
    }
  }

  /** Relance les envois s'ils sont arrêtés (après une reconnexion, par exemple). */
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

/** Names of the files an account still has to send (ADR 0019: listed before a reset). */
export async function pendingFileNames(accountId: string): Promise<string[]> {
  const name = `trameo:${accountId}:fichiers`;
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
 * L'hôte des fichiers d'un éditeur, pour un espace. Il reste le même objet quand la taille
 * maximale arrive du serveur ou que les droits changent : un nouvel hôte recréerait l'éditeur.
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
