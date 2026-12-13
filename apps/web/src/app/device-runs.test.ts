import { beforeEach, describe, expect, it, vi } from "vitest";

const post = vi.fn();
vi.mock("./api.ts", () => ({ api: { POST: (...args: unknown[]) => post(...args) } }));

const store = new Map<string, string>();
vi.stubGlobal("localStorage", {
  getItem: (key: string) => store.get(key) ?? null,
  setItem: (key: string, value: string) => store.set(key, value),
});

const { pendingDeviceRuns, queueDeviceRun, sendDeviceRuns } = await import("./device-runs.ts");

const run = (id: string) =>
  ({
    id,
    device: "Laptop",
    started_at: "2026-12-13T08:00:00Z",
    definition_at: "2026-12-13T07:00:00Z",
    finished: true,
    failed: false,
    error: null,
    log: [],
    cursor: [],
    variables: {},
  }) as never;

describe("device runs", () => {
  beforeEach(() => {
    store.clear();
    post.mockReset();
  });

  it("sends after an empty queue, keeps what the server could not take", async () => {
    await sendDeviceRuns();
    expect(post).not.toHaveBeenCalled();

    queueDeviceRun("p", "b", run("r1"));
    queueDeviceRun("p", "b", run("r2"));
    queueDeviceRun("p", "b", run("r3"));
    post
      .mockResolvedValueOnce({ response: { status: 201 } })
      .mockResolvedValueOnce({ response: { status: 503 } })
      .mockResolvedValueOnce({ response: { status: 403 } });
    await sendDeviceRuns();
    expect(post).toHaveBeenCalledTimes(3);
    // Recorded and refused: let go; the server error: tried again.
    expect(pendingDeviceRuns()).toBe(1);

    post.mockRejectedValueOnce(new TypeError("offline"));
    await sendDeviceRuns();
    expect(pendingDeviceRuns()).toBe(1);
    post.mockResolvedValueOnce({ response: { status: 201 } });
    await sendDeviceRuns();
    expect(pendingDeviceRuns()).toBe(0);
  });
});
