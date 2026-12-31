// @vitest-environment happy-dom
/** After a restore: a server that cannot answer yet (#1000), several tabs (#1048). */
import { ProbeRefused, probeLocalDocuments } from "@trameo/sync/probe";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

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
  clearLocalDocuments: vi.fn(async () => {}),
  localDocumentIds: async () => ["page"],
}));
vi.mock("@trameo/sync/probe", () => ({
  ProbeRefused: class extends Error {},
  probeLocalDocuments: vi.fn(),
}));

const clear = vi.mocked((await import("@trameo/sync/indexeddb")).clearLocalDocuments);
const { forgetGenerationCheck, startWithGeneration } = await import("./generation.tsx");
const probe = vi.mocked(probeLocalDocuments);
const reload = vi.fn();

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  vi.spyOn(location, "reload").mockImplementation(reload);
  localStorage.setItem("trameo.generation.alice", "before");
  probe.mockReset();
  clear.mockReset();
  reload.mockReset();
});

afterEach(() => {
  forgetGenerationCheck();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

it("waits longer and longer while the server gives no ticket, then goes on", async () => {
  probe.mockRejectedValue(new Error("sync ticket: 503"));
  void startWithGeneration("alice");
  await vi.advanceTimersByTimeAsync(1000);
  expect(probe).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(probe.mock.calls.length).toBeLessThan(7);
  expect(reload).not.toHaveBeenCalled();
  probe.mockResolvedValue([]);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(reload).toHaveBeenCalledTimes(1);
  expect(localStorage.getItem("trameo.generation.alice")).toBe("after");
});

it("reloads at once when the session has ended", async () => {
  probe.mockRejectedValue(new ProbeRefused("unauthorized"));
  void startWithGeneration("alice");
  await vi.advanceTimersByTimeAsync(10);
  expect(reload).toHaveBeenCalledTimes(1);
  expect(localStorage.getItem("trameo.generation.alice")).toBe("before");
});

it("stops trying once the account has left", async () => {
  probe.mockRejectedValue(new Error("sync ticket: 503"));
  void startWithGeneration("alice");
  await vi.advanceTimersByTimeAsync(10);
  forgetGenerationCheck();
  await vi.advanceTimersByTimeAsync(200_000);
  expect(probe).toHaveBeenCalledTimes(1);
  expect(reload).not.toHaveBeenCalled();
});

it("keeps the local copies of another tab that has already started over (#1048)", async () => {
  probe.mockImplementation(async () => {
    localStorage.setItem("trameo.generation.alice", "after");
    return [];
  });
  void startWithGeneration("alice");
  await vi.advanceTimersByTimeAsync(10);
  expect(clear).not.toHaveBeenCalled();
  expect(reload).toHaveBeenCalledTimes(1);
});

it("does not erase the local copies while another tab does (#1048)", async () => {
  let release = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  const request = vi.fn(async (_name: string, run: () => Promise<void>) => {
    await held;
    await run();
  });
  vi.stubGlobal("navigator", { ...navigator, locks: { request } });
  probe.mockResolvedValue([]);
  void startWithGeneration("alice");
  await vi.advanceTimersByTimeAsync(10);
  expect(request).toHaveBeenCalledTimes(1);
  // The other tab ends: it stores the generation before it lets go.
  localStorage.setItem("trameo.generation.alice", "after");
  release();
  await vi.advanceTimersByTimeAsync(10);
  vi.unstubAllGlobals();
  expect(clear).not.toHaveBeenCalled();
  expect(reload).toHaveBeenCalledTimes(1);
});

it("keeps what another account stored (#1058)", async () => {
  localStorage.setItem("trameo.user", '{"id":"alice"}');
  localStorage.setItem("trameo.unsent.alice", '{"page":"a"}');
  localStorage.setItem("trameo.unsent.bob", '{"page":"b"}');
  localStorage.setItem("trameo.expanded", "[]");
  probe.mockResolvedValue([]);
  void startWithGeneration("alice");
  await vi.advanceTimersByTimeAsync(10);
  expect(localStorage.getItem("trameo.unsent.alice")).toBeNull();
  expect(localStorage.getItem("trameo.expanded")).toBeNull();
  expect(localStorage.getItem("trameo.unsent.bob")).toBe('{"page":"b"}');
});

it("starts again when the local copies cannot be erased (#1058)", async () => {
  probe.mockResolvedValue([]);
  clear.mockRejectedValue(new Error("no database"));
  void startWithGeneration("alice");
  await vi.advanceTimersByTimeAsync(10);
  expect(reload).toHaveBeenCalledTimes(1);
  expect(localStorage.getItem("trameo.generation.alice")).toBe("before");
});

it("erases nothing for an account that left during the comparison (#1058)", async () => {
  let answer = (_: never[]) => {};
  probe.mockReturnValue(
    new Promise((resolve) => {
      answer = resolve;
    }),
  );
  void startWithGeneration("alice");
  await vi.advanceTimersByTimeAsync(10);
  forgetGenerationCheck();
  answer([]);
  await vi.advanceTimersByTimeAsync(10);
  expect(clear).not.toHaveBeenCalled();
  expect(reload).not.toHaveBeenCalled();
});
