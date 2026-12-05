/**
 * Multiplexed frames of `/sync`: `varString(docId)` followed by a `y-protocols` message.
 * The server counterpart is `server/src/trameo/sync/protocol.py`.
 */
import * as decoding from "lib0/decoding";
import * as encoding from "lib0/encoding";

export const MESSAGE_SYNC = 0;
export const MESSAGE_AWARENESS = 1;
/** Sent by the server only: access denied (`y-protocols/auth`). */
export const MESSAGE_AUTH = 2;

export const DOC_ID_PATTERN = /^[A-Za-z0-9_-]{1,64}$/;

/** Starts a frame for `docId`; the y-protocols message is then written into the encoder. */
export function startFrame(docId: string, messageType: number): encoding.Encoder {
  const encoder = encoding.createEncoder();
  encoding.writeVarString(encoder, docId);
  encoding.writeVarUint(encoder, messageType);
  return encoder;
}

export interface IncomingFrame {
  docId: string;
  messageType: number;
  decoder: decoding.Decoder;
}

export function readFrame(data: Uint8Array): IncomingFrame {
  const decoder = decoding.createDecoder(data);
  const docId = decoding.readVarString(decoder);
  const messageType = decoding.readVarUint(decoder);
  return { docId, messageType, decoder };
}
