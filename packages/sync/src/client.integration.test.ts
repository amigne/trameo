/**
 * Compatibilité Yjs (navigateur) ↔ pycrdt (serveur Python), sur un vrai serveur.
 *
 *   TRAMEO_SYNC_URL=ws://localhost:8000/sync TRAMEO_SESSION=<jeton> pnpm --filter @trameo/sync test
 *
 * Sans TRAMEO_SYNC_URL, ces tests sont ignorés. Les pages créées sont supprimées à la fin.
 */
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { SyncClient } from "./client.ts";
import {
  AuthWebSocket,
  declarePage,
  forgetPage,
  loadGeneration,
  type OpenTestDocument,
  personalWorkspace,
  syncUrl as url,
} from "./testing.ts";

const clients: SyncClient[] = [];
let tree: SyncClient;
let root: OpenTestDocument;
const created: string[] = [];

function client(WebSocketImpl: typeof WebSocket = AuthWebSocket): SyncClient {
  const c = new SyncClient({
    url: url ?? "",
    WebSocket: WebSocketImpl,
    minReconnectDelay: 50,
    maxReconnectDelay: 200,
  });
  clients.push(c);
  c.connect();
  return c;
}

/** Une nouvelle page de l'espace de test : seul un tel document est autorisé. */
function newDocId(): string {
  const id = declarePage(root.doc);
  created.push(id);
  return id;
}

async function until(predicate: () => boolean, ms = 5000): Promise<void> {
  const deadline = Date.now() + ms;
  while (!predicate()) {
    if (Date.now() > deadline) throw new Error("délai dépassé");
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
}

beforeAll(async () => {
  if (!url) return;
  await loadGeneration();
  const workspace = await personalWorkspace();
  tree = new SyncClient({ url, WebSocket: AuthWebSocket });
  tree.connect();
  root = tree.open(workspace.root_doc_id);
  await until(() => root.synced);
});

afterAll(async () => {
  if (!url) return;
  for (const id of created) forgetPage(root.doc, id);
  await new Promise((resolve) => setTimeout(resolve, 200));
  tree.destroy();
});

afterEach(() => {
  for (const c of clients.splice(0)) c.destroy();
});

describe.skipIf(!url)("synchro avec le serveur", () => {
  it("sans session, le client cesse de se reconnecter", async () => {
    const anonymous = client(WebSocket);
    await until(() => anonymous.status === "unauthorized");
  });

  it("un document hors de tout espace accessible n'est pas servi", async () => {
    const other = client().open(`space-${crypto.randomUUID()}`);
    await until(() => other.denied === "read");
    expect(other.synced).toBe(false);
  });

  it("deux clients convergent, accents compris", async () => {
    const id = newDocId();
    const a = client().open(id);
    const b = client().open(id);
    await until(() => a.synced && b.synced);

    a.doc.getText("t").insert(0, "Déjà écrit");
    await until(() => b.doc.getText("t").toString() === "Déjà écrit");
    b.doc.getText("t").insert(0, "« ");
    await until(() => a.doc.getText("t").toString() === "« Déjà écrit");
  });

  it("le contenu survit à la fermeture de tous les clients", async () => {
    const id = newDocId();
    const first = client();
    const a = first.open(id);
    await until(() => a.synced);
    a.doc.getText("t").insert(0, "persistant");
    await new Promise((resolve) => setTimeout(resolve, 300));
    first.destroy();

    const b = client().open(id);
    await until(() => b.doc.getText("t").toString() === "persistant");
  });

  it("fusionne des modifications faites hors ligne des deux côtés", async () => {
    const id = newDocId();
    const ca = client();
    const a = ca.open(id);
    const b = client().open(id);
    await until(() => a.synced && b.synced);
    a.doc.getText("t").insert(0, "milieu");
    await until(() => b.doc.getText("t").toString() === "milieu");

    ca.disconnect();
    a.doc.getText("t").insert(0, "début ");
    b.doc.getText("t").insert(b.doc.getText("t").length, " fin");
    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(b.doc.getText("t").toString()).toBe("milieu fin"); // a est hors ligne

    ca.connect();
    await until(
      () =>
        a.doc.getText("t").toString() === "début milieu fin" &&
        b.doc.getText("t").toString() === "début milieu fin",
    );
  });
});
