// @vitest-environment happy-dom
/** Leaving the page while a CSV file is imported (#1153). */
import { createDatabase, databaseRows, pagesOf, readTree } from "@trameo/workspace";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as Y from "yjs";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ROOT = "root";
const app = vi.hoisted(() => ({
  root: null as unknown,
  documents: new Map<string, unknown>(),
  open: new Map<string, number>(),
  told: [] as string[],
}));

vi.mock("./sync.ts", () => ({
  holdDocument: async (id: string) => {
    app.open.set(id, (app.open.get(id) ?? 0) + 1);
    return {
      doc: app.documents.get(id),
      release: () => app.open.set(id, (app.open.get(id) ?? 0) - 1),
    };
  },
}));
vi.mock("./workspace.tsx", () => ({
  useWorkspace: () => ({
    info: { root_doc_id: "root" },
    doc: app.root,
    tree: readTree(app.root as Y.Doc),
  }),
}));
vi.mock("./people.ts", () => ({ useMembers: () => ({ people: [] }) }));
vi.mock("./toasts.tsx", () => ({ notify: (message: string) => app.told.push(message) }));

const { CsvImportDialog } = await import("./CsvImportDialog.tsx");

const host = document.createElement("div");
let root = new Y.Doc();
let db = new Y.Doc();
let id = "";

beforeEach(() => {
  root = new Y.Doc();
  db = new Y.Doc();
  id = createDatabase(root);
  app.root = root;
  app.documents.set(ROOT, root).set(id, db);
  app.open.clear();
  app.told.length = 0;
  history.replaceState(null, "", `/p/${id}`);
  document.body.append(host);
});
afterEach(() => document.body.replaceChildren());

async function start() {
  const view = createRoot(host);
  await act(async () =>
    view.render(
      <CsvImportDialog destination={{ id, title: "Base", doc: db }} onClose={() => {}} />,
    ),
  );
  const lines = Array.from({ length: 600 }, (_, n) => `Row ${n},Text ${n}`);
  const file = new File([["Name,Note", ...lines].join("\n")], "rows.csv");
  const input = document.querySelector<HTMLInputElement>('input[type="file"]');
  if (!input) throw new Error("no field");
  Object.defineProperty(input, "files", { value: [file] });
  await act(async () => input.dispatchEvent(new Event("change", { bubbles: true })));
  const button = await vi.waitFor(() => {
    const found = [...document.querySelectorAll("button")].find((b) => b.textContent === "Import");
    if (!found || found.disabled) throw new Error("not ready");
    return found;
  });
  act(() => button.click());
  return view;
}

const filled = () => [...pagesOf(db).values()].length;

it("keeps both documents open to the end, and leaves the person where they went", async () => {
  const view = await start();
  expect(filled()).toBeLessThan(600);
  act(() => {
    history.pushState(null, "", "/trash");
    view.unmount();
  });
  expect([app.open.get(ROOT), app.open.get(id)]).toEqual([1, 1]);
  await vi.waitFor(() => expect(app.told).toHaveLength(1));
  expect(databaseRows(readTree(root), id)).toHaveLength(600);
  expect(filled()).toBe(600);
  expect([app.open.get(ROOT), app.open.get(id)]).toEqual([0, 0]);
  expect(location.pathname).toBe("/trash");
});
