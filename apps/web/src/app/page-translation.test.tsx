// @vitest-environment happy-dom
/** Reading a page in another language (#1017): what the window and the banner offer. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as Y from "yjs";
import type { Translation } from "./page-translation.tsx";

const server = vi.hoisted(() => ({
  connection: "online",
  status: {} as Record<string, unknown>,
  answer: null as ((signal: AbortSignal, emit: (event: unknown) => void) => Promise<void>) | null,
  sent: [] as unknown[],
}));
const page = new Y.Doc();
vi.mock("../modules.ts", () => ({ registry: {} }));
vi.mock("@trameo/editor", () => ({
  CONTENT_FIELD: "content",
  PageEditor: ({ editable }: { editable: boolean }) => <p>{editable ? "editable" : "content"}</p>,
}));
vi.mock("./history.tsx", () => ({ base64Bytes: () => Y.encodeStateAsUpdate(new Y.Doc()) }));
vi.mock("./labels.ts", () => ({ pageLabel: (title: string) => title }));
vi.mock("./session.tsx", () => ({ useUser: () => ({ preferences: { ai_confirm: true } }) }));
vi.mock("./sync.ts", () => ({
  useConnectionStatus: () => server.connection,
  useDocument: () => ({ document: { doc: page }, loaded: true }),
  useDocuments: () => ({ docs: NO_DOCS, version: 0 }),
}));
const NO_DOCS = new Map();
vi.mock("./api.ts", () => ({
  api: {
    GET: async (_path: string, { params }: { params: { query: { language: string | null } } }) => ({
      data: {
        available: true,
        reason: null,
        keys: [KEY],
        languages: ["de", "en", "fr"],
        ready: [],
        translation: null,
        ...(params.query.language ? server.status : { ...server.status, translation: null }),
      },
    }),
  },
}));
const KEY = { id: "k", label: "Qwen", models: ["m"], model: "m" };
vi.mock("./ai.tsx", () => ({
  KeyPicker: () => null,
  unavailableText: (reason: string) => `unavailable: ${reason}`,
  useKeyChoice: () => ({ key: KEY, model: "m", choose: () => {} }),
  streamAi: async (
    _path: string,
    body: unknown,
    signal: AbortSignal,
    emit: (event: unknown) => void,
  ) => {
    server.sent.push(body);
    await server.answer?.(signal, emit);
  },
}));

const { TranslateDialog, TranslatedPage, firstLanguage, languageNames, syncedIds } = await import(
  "./page-translation.tsx"
);

const MADE: Translation = {
  language: "de",
  direction: "ltr",
  title: "Reise",
  description: "",
  content: "",
  created_at: "2026-12-31T00:00:00Z",
};
let root: Root;
const text = () => document.body.textContent ?? "";
const button = (name: string) =>
  [...document.querySelectorAll("button")].find((b) => b.textContent === name);
const settle = () => act(() => vi.advanceTimersByTimeAsync(20));

async function render(node: ReactNode) {
  const client = new QueryClient();
  await act(async () =>
    root.render(<QueryClientProvider client={client}>{node}</QueryClientProvider>),
  );
  await settle();
}

const translated = vi.fn();
const closed = vi.fn();
const dialog = () => (
  <TranslateDialog
    workspaceId="w"
    pageId="p"
    open
    language="de"
    onOpenChange={closed}
    onTranslated={translated}
  />
);

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.useFakeTimers();
  server.connection = "online";
  server.status = {};
  server.answer = null;
  server.sent = [];
  localStorage.clear();
  root = createRoot(document.body.appendChild(document.createElement("div")));
});

afterEach(() => {
  act(() => root.unmount());
  document.body.replaceChildren();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("names the languages in the reader's one and starts from the last choice", () => {
  expect(languageNames(["en", "de", "ar"], "fr")).toEqual([
    ["de", "Allemand"],
    ["en", "Anglais"],
    ["ar", "Arabe"],
  ]);
  const codes = ["de", "en", "fr"];
  expect(firstLanguage(codes, "fr-CH")).toBe("fr");
  expect(firstLanguage(codes, "nl")).toBe("en");
  localStorage.setItem("trameo.translation.language", "de");
  expect(firstLanguage(codes, "fr-CH")).toBe("de");
});

it("finds the synced blocks of a content, nested ones included", () => {
  const doc = new Y.Doc();
  const block = (id: string) => {
    const node = new Y.XmlElement("syncedBlock");
    node.setAttribute("syncId", id);
    return node;
  };
  const quote = new Y.XmlElement("blockquote");
  quote.insert(0, [block("b"), block("a")]);
  doc.getXmlFragment("content").insert(0, [block("a"), quote]);
  expect(syncedIds(doc)).toEqual(["a", "b"]);
  expect(syncedIds(null)).toEqual([]);
});

it("translates, and shows what is sent and the progress", async () => {
  let finish = () => {};
  server.answer = async (_signal, emit) => {
    emit({ kind: "progress", done: 1, total: 4 });
    await new Promise<void>((resolve) => {
      finish = resolve;
    });
    emit({ kind: "done", translation: MADE });
  };
  await render(dialog());
  expect(text()).toContain("the text of the page, to Qwen (m)");
  act(() => button("Translate")?.click());
  await settle();
  expect(document.querySelector("progress")?.value).toBe(1);
  expect(server.sent).toEqual([
    { workspace_id: "w", page_id: "p", language: "de", key_id: "k", model: "m" },
  ]);
  finish();
  await settle();
  expect(translated).toHaveBeenCalledWith(MADE);
});

it("says why a translation failed, and offers to try again", async () => {
  server.answer = async (_signal, emit) =>
    emit({ kind: "error", reason: "translation_incomplete" });
  await render(dialog());
  act(() => button("Translate")?.click());
  await settle();
  expect(document.querySelector('[role="alert"]')?.textContent).toContain("nothing was kept");
  expect(button("Translate")?.disabled).toBe(false);
  expect(translated).not.toHaveBeenCalled();
});

it("stops the request when the window closes", async () => {
  let signal: AbortSignal | null = null;
  server.answer = async (given) => {
    signal = given;
    await new Promise(() => {});
  };
  await render(dialog());
  act(() => button("Translate")?.click());
  await settle();
  act(() => button("Stop")?.click());
  expect(closed).toHaveBeenCalledWith(false);
  await render(null);
  expect((signal as AbortSignal | null)?.aborted).toBe(true);
  expect(translated).not.toHaveBeenCalled();
});

it("shows a translation already made without sending anything, even without a key", async () => {
  server.status = { reason: "no_key", keys: [], ready: ["de"], translation: MADE };
  await render(dialog());
  expect(text()).toContain("German (translated)");
  act(() => button("Show the translation")?.click());
  await settle();
  expect(translated).toHaveBeenCalledWith(MADE);
  expect(server.sent).toEqual([]);
});

it("says that it needs the network, or a key", async () => {
  server.connection = "offline";
  await render(dialog());
  expect(text()).toContain("needs the network");
  expect(button("Translate")).toBeUndefined();
  server.connection = "online";
  server.status = { reason: "no_key", keys: [] };
  await render(dialog());
  expect(text()).toContain("unavailable: no_key");
  expect(button("Translate")?.disabled).toBe(true);
});

it("shows the translation read-only, and says when the page has changed", async () => {
  server.status = { translation: MADE };
  const again = vi.fn();
  await render(
    <TranslatedPage
      workspaceId="w"
      pageId="p"
      translation={MADE}
      title="Trip"
      icon={null}
      hosts={{ files: null, pages: null, people: null, dates: null, databases: null }}
      widthClass=""
      onAgain={again}
      onClose={closed}
    />,
  );
  expect(document.querySelector("article")?.lang).toBe("de");
  expect(document.querySelector("article")?.textContent).toBe("Reisecontent");
  expect(document.activeElement?.getAttribute("aria-label")).toBe("Translation: German");
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(text()).toContain("Translated by AI");

  server.status = {};
  act(() => page.getMap("any").set("a", 1));
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(text()).toContain("The page has changed");
  act(() => button("Translate again")?.click());
  expect(again).toHaveBeenCalled();
  act(() => button("Show the original")?.click());
  expect(closed).toHaveBeenCalled();
});
