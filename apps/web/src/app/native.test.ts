import { describe, expect, it } from "vitest";
import { nativeSyncUrl, serverOrigin } from "./native.ts";

describe("native clients (ADR 0041)", () => {
  it("reads the server address a person types", () => {
    expect(serverOrigin("notes.example.org")).toBe("https://notes.example.org");
    expect(serverOrigin("  https://notes.example.org/ ")).toBe("https://notes.example.org");
    expect(serverOrigin("https://notes.example.org/page/abc")).toBe("https://notes.example.org");
    expect(serverOrigin("http://192.168.1.20:8080")).toBe("http://192.168.1.20:8080");
    expect(serverOrigin("ftp://notes.example.org")).toBeNull();
    expect(serverOrigin("")).toBeNull();
    expect(serverOrigin("not an address")).toBeNull();
  });

  it("syncs with the server's WebSocket", () => {
    expect(nativeSyncUrl("https://notes.example.org")).toBe("wss://notes.example.org/sync");
    expect(nativeSyncUrl("http://192.168.1.20:8080")).toBe("ws://192.168.1.20:8080/sync");
  });
});
