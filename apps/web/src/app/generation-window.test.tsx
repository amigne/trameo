// @vitest-environment happy-dom
/** Pages cannot be edited while the local copies are checked after a restore (#1049). */
import { type LocalDocument, probeLocalDocuments } from "@trameo/sync/probe";
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import * as Y from "yjs";

vi.mock("../modules.ts", () => ({ registry: {} }));
vi.mock("./workspace.tsx", () => ({ pageLabel: (title: string) => title }));
vi.mock("./api.ts", () => ({ api: { GET: async () => ({ data: { generation: "after" } }) } }));
vi.mock("./files.ts", () => ({
  pendingFileNames: async () => [],
  startFiles: () => ({ resume: () => {} }),
  stopFiles: () => {},
}));
vi.mock("./sync.ts", () => ({
  connectSync: () => {},
  stopSync: () => {},
  syncUrl: () => "wss://trameo.example/sync",
}));
vi.mock("@trameo/sync/indexeddb", () => ({
  clearLocalDocuments: async () => {},
  localDocumentIds: async () => ["page"],
}));
vi.mock("@trameo/sync/probe", () => ({
  ProbeRefused: class extends Error {},
  probeLocalDocuments: vi.fn(),
}));

const { GenerationDialog, forgetGenerationCheck, startWithGeneration } = await import(
  "./generation.tsx"
);
const probe = vi.mocked(probeLocalDocuments);
const text = () => document.querySelector('[role="dialog"]')?.textContent ?? "";
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.useFakeTimers();
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  vi.spyOn(location, "reload").mockImplementation(() => undefined);
  localStorage.setItem("trameo.generation.alice", "before");
  root = createRoot(document.body.appendChild(document.createElement("div")));
  act(() => root.render(<GenerationDialog />));
});

afterEach(() => {
  act(() => forgetGenerationCheck());
  act(() => root.unmount());
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

it("shows a window from the start of the check to the reload", async () => {
  expect(text()).toBe("");
  probe.mockRejectedValueOnce(new Error("sync ticket: 503"));
  void startWithGeneration("alice");
  await act(() => vi.advanceTimersByTimeAsync(10));
  expect(text()).toContain("Checking…");

  const lost: LocalDocument = { id: "page", doc: new Y.Doc(), missing: true };
  probe.mockResolvedValueOnce([lost]);
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(text()).toContain("1 changed page");
  const go = [...document.querySelectorAll("button")].find((b) =>
    b.textContent?.startsWith("Continue"),
  );
  await act(async () => go?.click());
  expect(text()).toContain("Checking…");
  expect(location.reload).toHaveBeenCalledTimes(1);
});

it("closes the window once the account has left", async () => {
  probe.mockRejectedValue(new Error("sync ticket: 503"));
  void startWithGeneration("alice");
  await act(() => vi.advanceTimersByTimeAsync(10));
  expect(text()).toContain("Checking…");
  act(() => forgetGenerationCheck());
  expect(text()).toBe("");
});

async function showList() {
  probe.mockResolvedValueOnce([{ id: "page", doc: new Y.Doc(), missing: true }]);
  void startWithGeneration("alice");
  await act(() => vi.advanceTimersByTimeAsync(10));
  expect(text()).toContain("1 changed page");
}

it("closes the list too once the account has left (#1058)", async () => {
  await showList();
  act(() => forgetGenerationCheck());
  expect(text()).toBe("");
  expect(location.reload).not.toHaveBeenCalled();
});

it("ends when another account signs in, in another tab (#1058)", async () => {
  localStorage.setItem("trameo.user", '{"id":"alice"}');
  await showList();
  const changed = () => window.dispatchEvent(new StorageEvent("storage", { key: "trameo.user" }));
  act(() => void changed());
  expect(text()).toContain("1 changed page");
  localStorage.setItem("trameo.user", '{"id":"bob"}');
  act(() => void changed());
  expect(text()).toBe("");
  expect(location.reload).toHaveBeenCalledTimes(1);
});

it("has no close button, and announces the list (#1058)", async () => {
  await showList();
  expect(document.querySelector('[aria-label="Close"]')).toBeNull();
  expect(document.querySelector('[role="status"]')?.textContent).toContain("1 changed page");
});
