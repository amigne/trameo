/**
 * Export Markdown de bout en bout : le contenu est écrit au format exact de y-prosemirror
 * (comme le fait l'éditeur), relu par pycrdt sur le serveur, puis converti par les modules
 * Python. Le résultat doit être celui des cas partagés de `fixtures/blocks`.
 *
 *   TRAMEO_SYNC_URL=ws://localhost:8000/sync pnpm --filter @trameo/web test
 *
 * Sans TRAMEO_SYNC_URL, ces tests sont ignorés. Les pages créées sont supprimées à la fin.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { getSchema } from "@tiptap/core";
import { prosemirrorJSONToYXmlFragment } from "@tiptap/y-tiptap";
import { type BlockNode, CONTENT_FIELD } from "@trameo/editor";
import { SyncClient } from "@trameo/sync";
import { createPage, purgePage } from "@trameo/workspace";
import { afterAll, describe, expect, it } from "vitest";
import { modules, registry } from "./modules.ts";

const url = process.env.TRAMEO_SYNC_URL;
const httpBase = url?.replace(/^ws/, "http").replace(/\/sync$/, "") ?? "";
const schema = getSchema([...registry.extensions]);
const installed = new Set(modules.map((m) => m.id));

interface Fixture {
  description: string;
  modules?: string[];
  doc: BlockNode;
  markdown: string;
}

const dir = join(import.meta.dirname, "../../../fixtures/blocks");
const fixtures = readdirSync(dir)
  .filter((name) => name.endsWith(".json"))
  .sort()
  .map((name) => [name, JSON.parse(readFileSync(join(dir, name), "utf8")) as Fixture] as const)
  // Les blocs inconnus ne s'écrivent pas avec le schéma de l'éditeur (c'est leur principe).
  .filter(([, f]) => (f.modules ?? []).every((id) => installed.has(id)) && fits(f.doc));

function fits(node: BlockNode): boolean {
  return node.type in schema.nodes && (node.content ?? []).every(fits);
}

async function until(predicate: () => Promise<boolean>, ms = 8000): Promise<void> {
  const deadline = Date.now() + ms;
  while (!(await predicate())) {
    if (Date.now() > deadline) throw new Error("délai dépassé");
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
}

const client = url ? new SyncClient({ url }) : null;
afterAll(() => client?.destroy());

describe.skipIf(!client)("export Markdown par le serveur", () => {
  it("convertit le contenu écrit par y-prosemirror comme le client", async () => {
    if (!client) return;
    const response = await fetch(`${httpBase}/api/v1/workspaces`);
    const [workspace] = (await response.json()) as Array<{ root_doc_id: string }>;
    if (!workspace) throw new Error("aucun espace");
    client.connect();
    const root = client.open(workspace.root_doc_id);
    await until(async () => root.synced);

    const created: string[] = [];
    try {
      for (const [name, fixture] of fixtures) {
        const pageId = createPage(root.doc, { title: `Export ${name}` });
        created.push(pageId);
        const page = client.open(pageId);
        await until(async () => page.synced);
        prosemirrorJSONToYXmlFragment(schema, fixture.doc, page.doc.getXmlFragment(CONTENT_FIELD));

        const expected = `# Export ${name}\n\n${fixture.markdown}`.replace(/\n\n$/, "\n");
        let last = "";
        await until(async () => {
          const exported = await fetch(`${httpBase}/api/v1/pages/${pageId}/markdown`);
          last = exported.ok ? await exported.text() : String(exported.status);
          return last === expected;
        }).catch(() => {
          throw new Error(`${name} : export inattendu\n${last}\n--- attendu ---\n${expected}`);
        });
      }
      expect(created.length).toBeGreaterThan(3);
    } finally {
      for (const id of created) purgePage(root.doc, id);
    }
  });
});
