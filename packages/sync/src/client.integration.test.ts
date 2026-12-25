/**
 * Yjs (browser) ↔ pycrdt (Python server) compatibility, on a real server.
 *
 *   TRAMEO_SYNC_URL=ws://localhost:8000/sync TRAMEO_SESSION=<token> pnpm --filter @trameo/sync test
 *
 * Without TRAMEO_SYNC_URL, these tests are skipped. The pages created are deleted at the end.
 */
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import * as Y from "yjs";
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

/** A new page of the test workspace: only such a document is authorized. */
function newDocId(): string {
  const id = declarePage(root.doc);
  created.push(id);
  return id;
}

/** The text of the page's content, where the server lets a device write. */
function text(of: OpenTestDocument): Y.XmlText {
  const content = of.doc.getXmlFragment("content");
  if (content.length === 0) content.insert(0, [new Y.XmlText()]);
  return content.get(0) as Y.XmlText;
}

/** The same, without writing anything while it is empty. */
function read(of: OpenTestDocument): string {
  return of.doc.getXmlFragment("content").toString();
}

async function until(predicate: () => boolean, ms = 5000): Promise<void> {
  const deadline = Date.now() + ms;
  while (!predicate()) {
    if (Date.now() > deadline) throw new Error("timed out");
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

describe.skipIf(!url)("sync with the server", () => {
  it("without a session, the client stops reconnecting", async () => {
    const anonymous = client(WebSocket);
    await until(() => anonymous.status === "unauthorized");
  });

  it("a document outside any accessible workspace is not served", async () => {
    const other = client().open(`space-${crypto.randomUUID()}`);
    await until(() => other.denied === "read");
    expect(other.synced).toBe(false);
  });

  it("two clients converge, accents included", async () => {
    const id = newDocId();
    const a = client().open(id);
    const b = client().open(id);
    await until(() => a.synced && b.synced);

    text(a).insert(0, "Déjà écrit");
    await until(() => read(b) === "Déjà écrit");
    text(b).insert(0, "« ");
    await until(() => read(a) === "« Déjà écrit");
  });

  it("the content survives the closing of all clients", async () => {
    const id = newDocId();
    const first = client();
    const a = first.open(id);
    await until(() => a.synced);
    text(a).insert(0, "persistant");
    await new Promise((resolve) => setTimeout(resolve, 300));
    first.destroy();

    const b = client().open(id);
    await until(() => read(b) === "persistant");
  });

  it("merges changes made offline on both sides", async () => {
    const id = newDocId();
    const ca = client();
    const a = ca.open(id);
    const b = client().open(id);
    await until(() => a.synced && b.synced);
    text(a).insert(0, "milieu");
    await until(() => read(b) === "milieu");

    ca.disconnect();
    text(a).insert(0, "début ");
    text(b).insert(text(b).length, " fin");
    await new Promise((resolve) => setTimeout(resolve, 200));
    expect(read(b)).toBe("milieu fin"); // a is offline

    ca.connect();
    await until(() => read(a) === "début milieu fin" && read(b) === "début milieu fin");
  });
});
