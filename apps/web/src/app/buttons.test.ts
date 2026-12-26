// @vitest-environment happy-dom

import { beforeEach, expect, test, vi } from "vitest";
import * as Y from "yjs";

const { get, post, queued } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  queued: vi.fn(),
}));
vi.mock("./api.ts", () => ({ api: { GET: get, POST: post } }));
vi.mock("./device-runs.ts", () => ({ queueDeviceRun: queued, sendDeviceRuns: vi.fn() }));
vi.mock("./WorkspaceDialogs.tsx", () => ({ openWorkspaceSettings: vi.fn() }));

import { createButtonHost } from "./buttons.ts";

const BUTTON = {
  automation_id: "a",
  name: "Go",
  can_click: true,
  can_see_log: false,
  confirm: false,
  // The server does everything: a click without a network is only kept for later.
  definition: { steps: [], local_actions: [], offline_mode: "wait", updated_at: "" },
};
const dropped = () => Promise.reject(new TypeError("Failed to fetch"));

async function host() {
  const created = createButtonHost("page", "workspace", false, new Y.Doc());
  created.state("block");
  await vi.waitFor(() => expect(created.state("block")?.canClick).toBe(true));
  return created;
}

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  get.mockResolvedValue({ data: BUTTON });
});

test("a click the server cannot receive runs on the device", async () => {
  const button = await host();
  get.mockImplementation(dropped);
  await button.click("block", null);
  expect(post).not.toHaveBeenCalled();
  expect(queued).toHaveBeenCalledTimes(1);
});

test("a click whose answer is lost is not run again (#894)", async () => {
  const button = await host();
  post.mockImplementation(dropped);
  const outcome = await button.click("block", null);
  expect(outcome.state).toBe("failed");
  expect(post).toHaveBeenCalledTimes(1);
  expect(queued).not.toHaveBeenCalled();
});

test("a run is followed through a network that drops (#894)", async () => {
  const button = await host();
  post.mockResolvedValue({ data: { id: "run", state: "running" } });
  let polls = 0;
  get.mockImplementation((path: string) => {
    if (!path.endsWith("{run_id}")) return Promise.resolve({ data: BUTTON });
    polls += 1;
    return polls === 1 ? dropped() : Promise.resolve({ data: { state: "succeeded" } });
  });
  expect(await button.click("block", null)).toEqual({ state: "done" });
  expect(polls).toBe(2);
  expect(queued).not.toHaveBeenCalled();
});
