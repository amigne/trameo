/**
 * Outils des tests d'intégration (Node) : session de test et WebSocket qui la présente.
 *
 *   TRAMEO_SYNC_URL=ws://localhost:8000/sync TRAMEO_SESSION=<jeton> pnpm test
 *
 * `TRAMEO_SESSION` est la valeur du cookie `trameo_session` d'un compte de test
 * (voir `.github/workflows/ci.yml`).
 */
import * as Y from "yjs";
import type { OpenDocument, SyncClient } from "./client.ts";

export const syncUrl = process.env.TRAMEO_SYNC_URL;
export const httpBase = syncUrl?.replace(/^ws/, "http").replace(/\/sync$/, "") ?? "";
const session = process.env.TRAMEO_SESSION ?? "";

export function authHeaders(): Record<string, string> {
  return session ? { cookie: `trameo_session=${session}` } : {};
}

/** WebSocket de Node avec le cookie de session (le navigateur l'ajoute de lui-même). */
export const AuthWebSocket = class extends WebSocket {
  constructor(url: string | URL) {
    // Node (undici) accepte des en-têtes ; les types du DOM ne le savent pas.
    super(url, { headers: authHeaders() } as unknown as string[]);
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

/** L'espace personnel du compte de test. */
export async function personalWorkspace(): Promise<TestWorkspace> {
  const [workspace] = await getJson<TestWorkspace[]>("/api/v1/workspaces");
  if (!workspace) throw new Error("aucun espace");
  return workspace;
}

/**
 * Déclare une page dans l'arbre d'un espace (document racine déjà ouvert) : le serveur
 * n'autorise que les documents de pages d'un espace accessible.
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
