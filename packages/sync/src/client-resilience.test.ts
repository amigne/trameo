import * as encoding from "lib0/encoding";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as syncProtocol from "y-protocols/sync";
import * as Y from "yjs";
import { STABLE_CONNECTION, SyncClient } from "./client.ts";
import { MESSAGE_SYNC, startFrame } from "./frames.ts";

/** A WebSocket the test drives: `sockets` lists those created, in order. */
class FakeSocket {
  static sockets: FakeSocket[] = [];
  binaryType = "";
  readyState = 0;
  sent: Uint8Array[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: { code: number; reason: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(readonly url: string) {
    FakeSocket.sockets.push(this);
  }
  send(data: Uint8Array) {
    this.sent.push(data);
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  receive(data: Uint8Array) {
    this.onmessage?.({ data: data.slice().buffer });
  }
  close() {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.onclose?.({ code: 1006, reason: "" });
  }
}

const AsWebSocket = FakeSocket as unknown as typeof WebSocket;

function client(options: Partial<ConstructorParameters<typeof SyncClient>[0]> = {}) {
  return new SyncClient({
    url: "wss://x/sync",
    WebSocket: AsWebSocket,
    minReconnectDelay: 100,
    maxReconnectDelay: 100_000,
    ...options,
  });
}

function last(): FakeSocket {
  const socket = FakeSocket.sockets.at(-1);
  if (!socket) throw new Error("no socket");
  return socket;
}

/** The server's step 2 for `docId`: what the client lacks of an empty document. */
function step2(docId: string): Uint8Array {
  const encoder = startFrame(docId, MESSAGE_SYNC);
  syncProtocol.writeSyncStep2(encoder, new Y.Doc());
  return encoding.toUint8Array(encoder);
}

beforeEach(() => {
  FakeSocket.sockets = [];
  vi.useFakeTimers();
  vi.spyOn(Math, "random").mockReturnValue(0.5); // no jitter: delays as computed
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("sync client resilience (#553)", () => {
  it("backs off from a server that accepts and drops at once", () => {
    const sync = client();
    sync.connect();
    // 100, 200, 400… ms between attempts, never a fixed 100 ms loop.
    for (let i = 0; i < 8; i++) {
      last().open();
      last().close();
      vi.advanceTimersByTime(100 * 2 ** i - 1);
      expect(FakeSocket.sockets).toHaveLength(i + 1);
      vi.advanceTimersByTime(1);
      expect(FakeSocket.sockets).toHaveLength(i + 2);
    }
    sync.destroy();
  });

  it("starts again from the shortest delay after a completed sync", () => {
    const sync = client();
    const page = sync.open("page-a");
    sync.connect();
    for (let i = 0; i < 4; i++) {
      last().open();
      last().close();
      vi.advanceTimersByTime(100 * 2 ** i);
    }
    last().open();
    last().receive(step2("page-a"));
    expect(page.synced).toBe(true);
    last().close();
    vi.advanceTimersByTime(100);
    expect(FakeSocket.sockets).toHaveLength(6);
    sync.destroy();
  });

  it("starts again from the shortest delay after a stable connection", () => {
    const sync = client();
    sync.connect();
    for (let i = 0; i < 4; i++) {
      last().open();
      last().close();
      vi.advanceTimersByTime(100 * 2 ** i);
    }
    last().open();
    vi.advanceTimersByTime(STABLE_CONNECTION);
    last().close();
    vi.advanceTimersByTime(100);
    expect(FakeSocket.sockets).toHaveLength(6);
    sync.destroy();
  });

  it.each([
    ["in the document id", 4],
    ["before the sync message", 8],
  ])("closes the connection on a frame cut %s, then reconnects", (_, length) => {
    const sync = client();
    sync.open("page-a");
    sync.connect();
    const socket = last();
    socket.open();
    expect(() => socket.receive(step2("page-a").subarray(0, length))).not.toThrow();
    expect(socket.readyState).toBe(3);
    expect(sync.status).toBe("offline");
    vi.advanceTimersByTime(100);
    expect(FakeSocket.sockets).toHaveLength(2);
    sync.destroy();
  });

  it("retries when the WebSocket cannot be created", async () => {
    let refuse = true;
    const Refusing = class extends FakeSocket {
      constructor(url: string) {
        if (refuse) throw new Error("SyntaxError");
        super(url);
      }
    } as unknown as typeof WebSocket;
    const direct = client({ WebSocket: Refusing });
    expect(() => direct.connect()).not.toThrow();
    expect(direct.status).toBe("offline");
    refuse = false;
    vi.advanceTimersByTime(100);
    expect(FakeSocket.sockets).toHaveLength(1);
    expect(direct.status).toBe("connecting");
    direct.destroy();

    refuse = true;
    const ticketed = client({ WebSocket: Refusing, ticket: async () => "trs_1" });
    ticketed.connect();
    await vi.advanceTimersByTimeAsync(0);
    expect(ticketed.status).toBe("offline");
    refuse = false;
    await vi.advanceTimersByTimeAsync(100);
    expect(FakeSocket.sockets).toHaveLength(2);
    expect(last().url).toBe("wss://x/sync?ticket=trs_1");
    ticketed.destroy();
  });

  it("refuses to open a document once destroyed", () => {
    const sync = client();
    sync.destroy();
    expect(() => sync.open("page-a")).toThrow("destroyed");
  });
});
