/**
 * Arborescence de bout en bout : le client JS lit l'espace initialisé par le serveur
 * Python, le modifie, et la projection PostgreSQL suit.
 *
 *   TRAMEO_SYNC_URL=ws://localhost:8000/sync pnpm --filter @trameo/workspace test
 *
 * Sans TRAMEO_SYNC_URL, ces tests sont ignorés. Les pages créées sont supprimées à la fin.
 */
import { SyncClient } from "@trameo/sync";
import { afterEach, describe, expect, it } from "vitest";
import { createPage, movePage, purgePage, readTree, replaceText, titleText } from "./index.ts";

const url = process.env.TRAMEO_SYNC_URL;
const httpBase = url?.replace(/^ws/, "http").replace(/\/sync$/, "") ?? "";
const clients: SyncClient[] = [];

interface Workspace {
  id: string;
  name: string;
  root_doc_id: string;
}
interface ProjectedPage {
  id: string;
  parent_id: string | null;
  title: string;
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${httpBase}${path}`);
  if (!response.ok) throw new Error(`${path} : ${response.status}`);
  return (await response.json()) as T;
}

async function until(predicate: () => boolean | Promise<boolean>, ms = 8000): Promise<void> {
  const deadline = Date.now() + ms;
  while (!(await predicate())) {
    if (Date.now() > deadline) throw new Error("délai dépassé");
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
}

afterEach(() => {
  for (const c of clients.splice(0)) c.destroy();
});

describe.skipIf(!url)("arborescence avec le serveur", () => {
  it("lit l'espace initial, le modifie, et la projection suit", async () => {
    const [workspace] = await getJson<Workspace[]>("/api/v1/workspaces");
    if (!workspace) throw new Error("aucun espace");
    expect(workspace.root_doc_id).toBe(`space-${workspace.id}`);

    const client = new SyncClient({ url: url ?? "" });
    clients.push(client);
    client.connect();
    const root = client.open(workspace.root_doc_id);
    await until(() => root.synced);

    // La page d'accueil écrite par pycrdt se lit côté Yjs, types compris.
    const welcome = [...readTree(root.doc).pages.values()].find((p) => p.title === "Bienvenue");
    expect(welcome?.icon).toBe("👋");
    expect(typeof welcome?.createdAt).toBe("number");

    const parent = createPage(root.doc, { title: "Projet JS" });
    const child = createPage(root.doc, { title: "Tâche", parent });
    replaceText(
      titleText(root.doc, child) as NonNullable<ReturnType<typeof titleText>>,
      "Tâche accentuée é",
    );
    const projected = () =>
      getJson<ProjectedPage[]>(`/api/v1/workspaces/${workspace.id}/pages`).then(
        (pages) => new Map(pages.map((p) => [p.id, p])),
      );
    await until(async () => {
      const pages = await projected();
      return (
        pages.get(child)?.parent_id === parent && pages.get(child)?.title === "Tâche accentuée é"
      );
    });

    expect(movePage(root.doc, child, { parent: null, index: 0 })).toBe(true);
    await until(async () => (await projected()).get(child)?.parent_id === null);

    purgePage(root.doc, parent);
    purgePage(root.doc, child);
    await until(async () => {
      const pages = await projected();
      return !pages.has(parent) && !pages.has(child);
    });
  });
});
