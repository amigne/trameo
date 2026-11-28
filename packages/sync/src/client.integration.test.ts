/**
 * Compatibilité Yjs (navigateur) ↔ pycrdt (serveur Python), sur un vrai serveur.
 *
 *   TRAMEO_SYNC_URL=ws://localhost:8000/sync pnpm --filter @trameo/sync test
 *
 * Sans TRAMEO_SYNC_URL, ces tests sont ignorés.
 */
import { afterEach, describe, expect, it } from "vitest";
import { SyncClient } from "./client.ts";

const url = process.env.TRAMEO_SYNC_URL;
const clients: SyncClient[] = [];

function client(): SyncClient {
  const c = new SyncClient({ url: url ?? "", minReconnectDelay: 50, maxReconnectDelay: 200 });
  clients.push(c);
  c.connect();
  return c;
}

function newDocId(): string {
  return `js-${Math.random().toString(36).slice(2, 12)}`;
}

async function until(predicate: () => boolean, ms = 5000): Promise<void> {
  const deadline = Date.now() + ms;
  while (!predicate()) {
    if (Date.now() > deadline) throw new Error("délai dépassé");
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
}

afterEach(() => {
  for (const c of clients.splice(0)) c.destroy();
});

describe.skipIf(!url)("synchro avec le serveur", () => {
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
