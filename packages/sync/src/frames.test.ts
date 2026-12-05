import * as encoding from "lib0/encoding";
import { describe, expect, it } from "vitest";
import { MESSAGE_SYNC, readFrame, startFrame } from "./frames.ts";

describe("trames", () => {
  it("writes the same bytes as the Python server (varString in UTF-8 bytes)", () => {
    const encoder = startFrame("é", MESSAGE_SYNC);
    // See server/tests/test_sync_protocol.py: "é" → 02 C3 A9, then type 0.
    expect([...encoding.toUint8Array(encoder)]).toEqual([0x02, 0xc3, 0xa9, 0x00]);
  });

  it("reads the id and the type back", () => {
    const encoder = startFrame("page-1", MESSAGE_SYNC);
    encoding.writeVarUint(encoder, 2);
    const frame = readFrame(encoding.toUint8Array(encoder));
    expect(frame.docId).toBe("page-1");
    expect(frame.messageType).toBe(MESSAGE_SYNC);
  });
});
