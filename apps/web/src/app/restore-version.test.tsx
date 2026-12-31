// @vitest-environment happy-dom
/** Restoring a version of a page from its history. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createPage, PropertySnapshot, readTree, TagSnapshot } from "@trameo/workspace";
import { act, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import * as Y from "yjs";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const app = vi.hoisted(() => ({
  workspace: null as unknown,
  documents: new Map<string, unknown>(),
  restored: [] as unknown[],
}));
const CONTENT = { type: "doc", content: [] };

vi.mock("./workspace.tsx", async (original) => ({
  ...(await original<object>()),
  useWorkspace: () => app.workspace,
}));
vi.mock("./sync.ts", async (original) => ({
  ...(await original<object>()),
  useConnectionStatus: () => "online",
  useDocument: (id: string | null) => app.documents.get(id ?? "") ?? NONE,
}));
const USER = { id: "u", name: "U", email: "u@example.org", preferences: {} };
const NONE = { document: null, loaded: false, synced: false, denied: null };
vi.mock("./presence.tsx", () => ({
  PresenceAvatars: () => null,
  usePresence: () => ({ present: [], host: null }),
}));
vi.mock("./session.tsx", async (original) => ({
  ...(await original<object>()),
  useUser: () => USER,
  useSession: () => ({ state: { kind: "user", user: USER } }),
}));
vi.mock("@trameo/editor", async (original) => ({
  ...(await original<object>()),
  restoreContent: (_editor: unknown, content: unknown) => app.restored.push(content),
  PageEditor: ({ onEditor }: { onEditor?: (editor: unknown) => void }) => {
    // biome-ignore lint/correctness/useExhaustiveDependencies: mounted once.
    useEffect(() => {
      const nothing = () => {};
      const state = { doc: { descendants: nothing }, selection: { to: 0 } };
      const view = { dom: document.createElement("div") };
      onEditor?.({ isEmpty: false, on: nothing, off: nothing, state, commands: {}, view });
      return () => onEditor?.(null);
    }, []);
    return <p>the page itself</p>;
  },
}));
vi.mock("./history.tsx", async (original) => ({
  ...(await original<object>()),
  HistoryPanel: ({ onSelect }: { onSelect: (target: unknown) => void }) => (
    <button type="button" id="version" onClick={() => onSelect({ kind: "version", id: 1 })} />
  ),
  VersionPreview: ({ onRestore }: { onRestore: (content: unknown, entries: []) => void }) => (
    <button type="button" id="restore" onClick={() => onRestore(CONTENT, [])} />
  ),
}));
vi.mock("./page-translation.tsx", () => ({
  useTranslationOffered: () => true,
  TranslateDialog: ({ onTranslated }: { onTranslated: (made: unknown) => void }) => (
    <button type="button" id="translate" onClick={() => onTranslated({ language: "fr" })} />
  ),
  TranslatedPage: () => <p>the translation</p>,
}));

// Nothing here needs the server.
vi.stubGlobal("fetch", async () => new Response("{}", { status: 503 }));

const { PageView } = await import("./PageView.tsx");

it.each([false, true])("writes its content, a translation being shown: %s", async (translated) => {
  app.restored.length = 0;
  const doc = new Y.Doc();
  const id = createPage(doc, { title: "Page" });
  app.documents.set(id, {
    document: {
      id,
      doc: new Y.Doc(),
      awareness: null,
      synced: true,
      denied: null,
      onSynced: () => () => {},
      onDenied: () => () => {},
    },
    loaded: true,
    synced: true,
    denied: null,
  });
  app.workspace = {
    info: { id: "00000000-0000-4000-8000-000000000001", name: "W", role: "owner", personal: false },
    workspaces: [],
    select: () => {},
    canWrite: true,
    canComment: true,
    canManage: true,
    doc,
    tree: readTree(doc),
    tags: new TagSnapshot([]),
    properties: new PropertySnapshot([]),
    loaded: true,
    synced: true,
    settled: true,
    failed: false,
  };
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const queries = new QueryClient({ defaultOptions: { queries: { enabled: false } } });
  await act(async () =>
    root.render(
      <QueryClientProvider client={queries}>
        <PageView pageId={id} />
      </QueryClientProvider>,
    ),
  );
  const click = (selector: string) =>
    act(async () => host.querySelector<HTMLElement>(selector)?.click());
  if (translated) {
    await click("#translate");
    expect(host.textContent).toContain("the translation");
  }
  await click('[aria-label="History"]');
  await click("#version");
  await click("#restore");
  expect(host.textContent).toContain("the page itself");
  expect(host.textContent).not.toContain("the translation");
  await vi.waitFor(() => expect(app.restored).toEqual([CONTENT]));
  await act(async () => root.unmount());
  host.remove();
});
