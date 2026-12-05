/**
 * Tree end to end: the JS client reads the workspace initialized by the Python server,
 * changes it, and the PostgreSQL projection follows.
 *
 *   TRAMEO_SYNC_URL=ws://localhost:8000/sync TRAMEO_SESSION=<token> pnpm --filter @trameo/workspace test
 *
 * Without TRAMEO_SYNC_URL, these tests are skipped. The pages created are deleted at the end.
 */
import { SyncClient } from "@trameo/sync";
import { AuthWebSocket, getJson, loadGeneration, syncUrl as url } from "@trameo/sync/testing";
import { afterEach, describe, expect, it } from "vitest";
import { createPage, movePage, purgePage, readTree, replaceText, titleText } from "./index.ts";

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

async function until(predicate: () => boolean | Promise<boolean>, ms = 8000): Promise<void> {
  const deadline = Date.now() + ms;
  while (!(await predicate())) {
    if (Date.now() > deadline) throw new Error("timed out");
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
}

afterEach(() => {
  for (const c of clients.splice(0)) c.destroy();
});

describe.skipIf(!url)("tree with the server", () => {
  it("reads the initial workspace, changes it, and the projection follows", async () => {
    const [workspace] = await getJson<Workspace[]>("/api/v1/workspaces");
    if (!workspace) throw new Error("no workspace");
    expect(workspace.root_doc_id).toBe(`space-${workspace.id}`);

    await loadGeneration();
    const client = new SyncClient({ url: url ?? "", WebSocket: AuthWebSocket });
    clients.push(client);
    client.connect();
    const root = client.open(workspace.root_doc_id);
    await until(() => root.synced);

    // The welcome page written by pycrdt (titled in the account language) reads on the Yjs side, types included.
    const welcome = [...readTree(root.doc).pages.values()].find((p) =>
      ["Welcome", "Bienvenue"].includes(p.title),
    );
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
