import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Awareness, applyAwarenessUpdate } from "y-protocols/awareness";
import * as syncProtocol from "y-protocols/sync";
import * as Y from "yjs";
import { CLOSE_UNAUTHORIZED, STABLE_CONNECTION, SyncClient } from "./client.ts";
import { MESSAGE_AWARENESS, MESSAGE_SYNC, readFrame, startFrame } from "./frames.ts";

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

describe("changes that another tab of the device stored (#988)", () => {
  /** The local copy that two tabs share, and the mark, renewed by each change. */
  function device() {
    const stored: Uint8Array[] = [];
    let mark: string | null = null;
    const change = (text: string) => {
      const doc = new Y.Doc();
      doc.getText("t").insert(0, text);
      stored.push(Y.encodeStateAsUpdate(doc));
      mark = `mark-${stored.length}`;
    };
    let reading: Promise<void> | null = null;
    const load = (doc: Y.Doc) => {
      for (const update of stored) Y.applyUpdate(doc, update, "indexeddb");
    };
    const tab = () =>
      client({
        persistence: (_id, doc) => {
          load(doc);
          return {
            whenSynced: Promise.resolve(),
            refresh: async () => {
              load(doc);
              await reading;
            },
            destroy: () => {},
          };
        },
        unsentMark: () => mark,
        onUnsent: (_id, unsent, lifted) => {
          if (!unsent && lifted === mark) mark = null;
          if (unsent) mark = "doubt";
        },
      });
    return {
      change,
      tab,
      mark: () => mark,
      hold: (promise: Promise<void>) => {
        reading = promise;
      },
    };
  }

  const answer = () => {
    last().open();
    last().receive(step1("page-a"));
    last().receive(step2("page-a"));
  };
  const text = (socket: FakeSocket) => received(socket, "page-a").getText("t").toString();

  it("are sent by the tab that never loaded them, before the mark is lifted", async () => {
    const shared = device();
    const sync = shared.tab();
    const page = sync.open("page-a");
    await page.whenLoaded;
    // The other tab changes the page offline, and is closed.
    shared.change("offline");
    sync.connect();
    answer();
    expect(shared.mark()).not.toBeNull();
    await vi.waitFor(() => expect(shared.mark()).toBeNull());
    expect(text(last())).toBe("offline");
    // Sent just before the connection drops: in doubt again.
    last().close();
    expect(shared.mark()).toBe("doubt");
    sync.destroy();
  });

  it("keep the mark when one comes while the local copy is read", async () => {
    const shared = device();
    const sync = shared.tab();
    const page = sync.open("page-a");
    await page.whenLoaded;
    shared.change("first");
    let read = () => {};
    shared.hold(new Promise((resolve) => (read = resolve)));
    sync.connect();
    answer();
    shared.change("second");
    const sent = vi.fn();
    page.onSent(sent);
    read();
    await vi.waitFor(() => expect(sent).toHaveBeenCalled());
    expect(shared.mark()).toBe("mark-2");
    sync.destroy();
  });

  it("keep the mark and the connection when the reading throws at once (#1052)", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const sync = client({
      persistence: () => ({
        whenSynced: Promise.resolve(),
        refresh: () => {
          throw new DOMException("The database connection is closing.", "InvalidStateError");
        },
        destroy: () => {},
      }),
      unsentMark: () => "mark-1",
    });
    const page = sync.open("page-a");
    await page.whenLoaded;
    const sent = vi.fn();
    page.onSent(sent);
    sync.connect();
    answer();
    await vi.advanceTimersByTimeAsync(50);
    expect(FakeSocket.sockets).toHaveLength(1);
    expect(sync.status).toBe("online");
    expect(sent).not.toHaveBeenCalled();
    expect(warn).toHaveBeenCalledWith("sync: local copy not read again", expect.anything());
    warn.mockRestore();
    sync.destroy();
  });

  it("keep the mark when the connection drops before they are sent", async () => {
    const shared = device();
    const sync = shared.tab();
    const page = sync.open("page-a");
    await page.whenLoaded;
    shared.change("offline");
    let read = () => {};
    shared.hold(new Promise((resolve) => (read = resolve)));
    sync.connect();
    answer();
    last().close();
    read();
    await vi.advanceTimersByTimeAsync(50);
    expect(shared.mark()).toBe("mark-1");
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

describe("presence while typing fast (#1065)", () => {
  const places = (socket: FakeSocket) =>
    socket.sent.flatMap((data) => {
      const frame = readFrame(data);
      if (frame.messageType !== MESSAGE_AWARENESS) return [];
      const awareness = new Awareness(new Y.Doc());
      applyAwarenessUpdate(awareness, decoding.readVarUint8Array(frame.decoder), null);
      const states = [...awareness.getStates().values()] as { cursor?: number }[];
      awareness.destroy();
      return [states.find((state) => "cursor" in state)?.cursor ?? null];
    });

  it("sends few states, and always the last one", () => {
    const sync = client();
    const page = sync.open("page-a");
    sync.connect();
    const socket = last();
    socket.open();
    socket.sent = [];
    // 300 keys in 1.5 s: beyond what the server lets through.
    for (let cursor = 1; cursor <= 300; cursor++) {
      page.awareness.setLocalState({ cursor });
      vi.advanceTimersByTime(5);
    }
    vi.advanceTimersByTime(100);
    const sent = places(socket);
    expect(sent[0]).toBe(1);
    expect(sent.at(-1)).toBe(300);
    expect(sent.length).toBeLessThan(20);
    // Then at once again, after a pause.
    vi.advanceTimersByTime(1000);
    page.awareness.setLocalState({ cursor: 7 });
    expect(places(socket).at(-1)).toBe(7);
    expect(places(socket).length).toBe(sent.length + 1);
  });

  it("says at once that this client left, and nothing after", () => {
    const sync = client();
    const page = sync.open("page-a");
    sync.connect();
    const socket = last();
    socket.open();
    page.awareness.setLocalState({ cursor: 1 });
    page.awareness.setLocalState({ cursor: 2 });
    page.release();
    vi.advanceTimersByTime(60_000);
    expect(places(socket).at(-1)).toBeNull();
  });
});
