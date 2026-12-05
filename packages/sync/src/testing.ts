/**
 * Tools of the integration tests (Node): test session and a WebSocket that presents it.
 *
 *   TRAMEO_SYNC_URL=ws://localhost:8000/sync TRAMEO_SESSION=<token> pnpm test
 *
 * `TRAMEO_SESSION` is the value of the `trameo_session` cookie of a test account
 * (see `.github/workflows/ci.yml`).
 */
import * as Y from "yjs";
import { type OpenDocument, type SyncClient, withGeneration } from "./client.ts";

export const syncUrl = process.env.TRAMEO_SYNC_URL;
export const httpBase = syncUrl?.replace(/^ws/, "http").replace(/\/sync$/, "") ?? "";
const session = process.env.TRAMEO_SESSION ?? "";

export function authHeaders(): Record<string, string> {
  return session ? { cookie: `trameo_session=${session}` } : {};
}

let generation: string | null = null;

/** Reads the restore generation of the test instance (ADR 0019), required by `/sync`. */
export async function loadGeneration(): Promise<void> {
  generation = (await getJson<{ generation: string }>("/api/v1/instance")).generation;
}

/**
 * Node's WebSocket with the session cookie (the browser adds it by itself) and the
 * instance's generation (after `loadGeneration`).
 */
export const AuthWebSocket = class extends WebSocket {
  constructor(url: string | URL) {
    const address = String(url);
    // Node (undici) accepts headers; the DOM types do not know it.
    super(address.includes("generation=") ? address : withGeneration(address, generation), {
      headers: authHeaders(),
    } as unknown as string[]);
  }
} as typeof WebSocket;

export async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${httpBase}${path}`, { headers: authHeaders() });
  if (!response.ok) throw new Error(`${path} : ${response.status}`);
  return (await response.json()) as T;
}

export interface TestWorkspace {
  id: string;
  name: string;
  root_doc_id: string;
}

/** The test account's personal workspace. */
export async function personalWorkspace(): Promise<TestWorkspace> {
  const [workspace] = await getJson<TestWorkspace[]>("/api/v1/workspaces");
  if (!workspace) throw new Error("no workspace");
  return workspace;
}

/**
 * Declares a page in a workspace's tree (root document already open): the server only
 * authorizes page documents of an accessible workspace.
 */
export function declarePage(root: Y.Doc, title = "test"): string {
  const id = crypto.randomUUID();
  const entry = new Y.Map<unknown>();
  root.transact(() => {
    root.getMap("pages").set(id, entry);
    entry.set("parent", null);
    entry.set("order", `z${Date.now()}`);
    entry.set("title", new Y.Text(title));
    entry.set("trashedAt", null);
    entry.set("createdAt", Date.now());
  });
  return id;
}

export function forgetPage(root: Y.Doc, id: string): void {
  root.getMap("pages").delete(id);
}

export type { OpenDocument as OpenTestDocument, SyncClient };
