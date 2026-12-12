/** The server-sent events of the assistant's answers and written pages (ADR 0032). */
import type { Schemas } from "@trameo/api-client";

export type ChatEvent =
  | {
      kind: "meta";
      /** Chat only. */
      conversation_id?: string;
      key_id: string;
      model: string;
      pages: { id: string; title: string }[];
      truncated: boolean;
      /** Chat with semantic search (ADR 0033): pages of the passages found and sent. */
      sources?: { id: string; title: string }[];
      /** The template of the location, sent with the request (ADR 0033). */
      template?: { id: string; title: string } | null;
    }
  | { kind: "delta"; text: string }
  | {
      kind: "done";
      input_tokens: number;
      output_tokens: number;
      /** A written page: the blocks to insert (ProseMirror JSON). */
      blocks?: unknown[];
      /** A page written as a database (#278): created on accepting, instead of blocks. */
      database?: Schemas["DatabaseSpec"] | null;
    }
  | { kind: "error"; reason: string };

/** Splits a stream of server-sent events into events; returns what is left unfinished. */
export function parseEvents(buffer: string, emit: (event: ChatEvent) => void): string {
  const blocks = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    let name = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) name = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (!data.length) continue;
    try {
      emit({ kind: name, ...JSON.parse(data.join("\n")) } as ChatEvent);
    } catch {
      // A malformed event is skipped.
    }
  }
  return rest;
}
