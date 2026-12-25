import * as encoding from "lib0/encoding";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as syncProtocol from "y-protocols/sync";
import * as Y from "yjs";
import { CLOSE_UNAUTHORIZED, STABLE_CONNECTION, SyncClient } from "./client.ts";
import { MESSAGE_SYNC, readFrame, startFrame } from "./frames.ts";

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

/** The server's step 1 for `docId`: it has nothing of it yet. */
function step1(docId: string): Uint8Array {
  const encoder = startFrame(docId, MESSAGE_SYNC);
  syncProtocol.writeSyncStep1(encoder, new Y.Doc());
  return encoding.toUint8Array(encoder);
}

/** What a server would hold after the frames sent into `socket` for `docId`. */
function received(socket: FakeSocket, docId: string): Y.Doc {
  const doc = new Y.Doc();
  for (const data of socket.sent) {
    const frame = readFrame(data);
    if (frame.docId !== docId || frame.messageType !== MESSAGE_SYNC) continue;
    syncProtocol.readSyncMessage(frame.decoder, encoding.createEncoder(), doc, null);
  }
  return doc;
}

describe("changes the server has not received (#860)", () => {
  function tracked() {
    const unsent = new Set<string>();
    const sync = client({
      onUnsent: (id, waiting) => {
        if (waiting) unsent.add(id);
        else unsent.delete(id);
      },
    });
    const page = sync.open("page-a");
    const write = () => page.doc.getText("t").insert(0, "x");
    const connect = () => {
      last().open();
      last().receive(step1("page-a"));
      last().receive(step2("page-a"));
    };
    return { sync, unsent, page, write, connect };
  }

  it("lists a document changed offline until it is sent", () => {
    const { sync, unsent, write, connect } = tracked();
    write();
    expect([...unsent]).toEqual(["page-a"]);
    sync.connect();
    connect();
    expect([...unsent]).toEqual([]);
    write();
    expect([...unsent]).toEqual([]);
    sync.destroy();
  });

  it("doubts the changes made shortly before the connection drops", () => {
    const { sync, unsent, write, connect } = tracked();
    sync.connect();
    connect();
    write();
    last().close();
    expect([...unsent]).toEqual(["page-a"]);
    vi.advanceTimersByTime(100);
    connect();
    vi.advanceTimersByTime(200_000);
    last().close();
    expect([...unsent]).toEqual([]);
    sync.destroy();
  });

  it("does not doubt them when the server ends the session", () => {
    const { sync, unsent, write, connect } = tracked();
    sync.connect();
    connect();
    write();
    last().onclose?.({ code: CLOSE_UNAUTHORIZED, reason: "" });
    expect([...unsent]).toEqual([]);
    write();
    expect([...unsent]).toEqual(["page-a"]);
    sync.destroy();
  });

  for (const [order, slow] of [
    ["before its local copy is loaded", true],
    ["after its local copy is loaded", false],
  ] as const) {
    it(`sends a document reopened for its changes, the server answering ${order}`, async () => {
      const stored = new Y.Doc();
      stored.getText("t").insert(0, "offline");
      let load = () => {};
      const unsent = new Set(["page-a"]);
      const sync = client({
        persistence: (_id, doc) => ({
          whenSynced: new Promise<void>((resolve) => {
            load = () => {
              Y.applyUpdate(doc, Y.encodeStateAsUpdate(stored), "indexeddb");
              resolve();
            };
          }),
          destroy: () => {},
        }),
        onUnsent: (id, waiting) => {
          if (!waiting) unsent.delete(id);
        },
      });
      // Like the application, which lets go of the page as soon as it is sent.
      const page = sync.open("page-a");
      const sent = vi.fn(() => page.release());
      page.onSent(sent);
      sync.connect();
      if (!slow) {
        load();
        await page.whenLoaded;
      }
      last().open();
      // The order of the server: what we lack, then what it has.
      last().receive(step2("page-a"));
      last().receive(step1("page-a"));
      if (slow) {
        expect(sent).not.toHaveBeenCalled();
        expect([...unsent]).toEqual(["page-a"]);
        load();
      }
      await vi.waitFor(() => expect(sent).toHaveBeenCalledOnce());
      expect([...unsent]).toEqual([]);
      expect(received(last(), "page-a").getText("t").toString()).toBe("offline");
      sync.destroy();
    });
  }

  it("does not list what comes from the local copy", () => {
    const { sync, unsent, page } = tracked();
    const other = new Y.Doc();
    other.getText("t").insert(0, "stored");
    Y.applyUpdate(page.doc, Y.encodeStateAsUpdate(other), "indexeddb");
    expect([...unsent]).toEqual([]);
    sync.destroy();
  });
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
