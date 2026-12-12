import { describe, expect, it } from "vitest";
import { SyncClient } from "./client.ts";

/** Records the addresses opened; never connects. */
function fakeSocket(opened: string[]) {
  return class {
    binaryType = "";
    readyState = 0;
    onopen: (() => void) | null = null;
    onmessage: (() => void) | null = null;
    onclose: ((event: { code: number; reason: string }) => void) | null = null;
    onerror: (() => void) | null = null;
    constructor(url: string) {
      opened.push(url);
    }
    send() {}
    close() {}
  } as unknown as typeof WebSocket;
}

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("sync tickets (ADR 0041)", () => {
  it("fetches a ticket before each connection", async () => {
    const opened: string[] = [];
    let n = 0;
    const client = new SyncClient({
      url: "wss://notes.example.org/sync",
      generation: "g1",
      WebSocket: fakeSocket(opened),
      ticket: async () => `trs_${++n}`,
    });
    client.connect();
    expect(client.status).toBe("connecting");
    await flush();
    expect(opened).toEqual(["wss://notes.example.org/sync?generation=g1&ticket=trs_1"]);
    client.disconnect();
    client.connect();
    await flush();
    expect(opened[1]).toBe("wss://notes.example.org/sync?generation=g1&ticket=trs_2");
    client.destroy();
  });

  it("stops when the credentials are refused, retries after a network failure", async () => {
    const opened: string[] = [];
    const refused = new SyncClient({
      url: "wss://x/sync",
      WebSocket: fakeSocket(opened),
      ticket: async () => null,
    });
    refused.connect();
    await flush();
    expect(refused.status).toBe("unauthorized");
    expect(opened).toEqual([]);

    let calls = 0;
    const offline = new SyncClient({
      url: "wss://x/sync",
      WebSocket: fakeSocket(opened),
      minReconnectDelay: 1,
      maxReconnectDelay: 1,
      ticket: async () => {
        calls += 1;
        if (calls === 1) throw new Error("network");
        return "trs_ok";
      },
    });
    offline.connect();
    await flush();
    expect(offline.status).not.toBe("unauthorized");
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(opened).toEqual(["wss://x/sync?ticket=trs_ok"]);
    offline.destroy();
  });

  it("drops a ticket that arrives after a disconnection", async () => {
    const opened: string[] = [];
    let give: (value: string) => void = () => {};
    const client = new SyncClient({
      url: "wss://x/sync",
      WebSocket: fakeSocket(opened),
      ticket: () => new Promise((resolve) => (give = resolve)),
    });
    client.connect();
    client.disconnect();
    give("trs_late");
    await flush();
    expect(opened).toEqual([]);
    expect(client.status).toBe("offline");
  });
});
