/** The server-sent events of the assistant's answers and written pages (ADR 0032). */
import type { Schemas } from "@trameo/api-client";
import type { AiAccess } from "@trameo/workspace";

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
  /** A tool of an MCP server (#217): running, then done, failed or refused. */
  | { kind: "tool"; id: string; server: string; tool: string; state: ToolState }
  /** A tool that waits for the person's answer before it runs. */
  | ({ kind: "confirm" } & ToolConfirm)
  /** MCP servers that could not be reached: the answer goes on without their tools. */
  | { kind: "tools_unavailable"; servers: string[] }
  | {
      kind: "done";
      input_tokens: number;
      output_tokens: number;
      /** A tool waits for the person's answer. */
      waiting?: boolean;
      /** A written page: the blocks to insert (ProseMirror JSON). */
      blocks?: unknown[];
      /** A page written as a database (#278): created on accepting, instead of blocks. */
      database?: Schemas["DatabaseSpec"] | null;
      /** Shows that an online model wrote it: sent back with a remark on it. */
      proof?: string | null;
      /** A generated cover (#650), in base64: stored only once accepted. */
      cover?: { data: string; media_type: string; name: string };
      /** A translated page (#1017). */
      translation?: Schemas["TranslationOut"];
    }
  /** A page being translated (#1017): how many of its texts are. */
  | { kind: "progress"; done: number; total: number }
  | { kind: "error"; reason: string };

export type ToolState = "running" | "done" | "failed" | "refused";

export interface ToolConfirm {
  pending_id: string;
  id: string;
  server: string;
  tool: string;
  description: string;
  arguments: Record<string, unknown>;
}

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

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  pages?: { id: string; title: string }[];
  /** An answer: the pages whose passages were found and sent (ADR 0033). */
  sources?: { id: string; title: string }[];
  error?: string | null;
  pending?: boolean;
  /** Tools of MCP servers called for this answer (#217). */
  tools?: { id: string; server: string; tool: string; state: ToolState }[];
  /** A tool waiting for the person's answer. */
  confirm?: ToolConfirm | null;
  /** MCP servers that could not be reached. */
  unavailable?: string[];
}

/** An event of an answer, applied to its message. */
export function applyEvent(
  update: (change: (message: ChatMessage) => ChatMessage) => void,
  event: ChatEvent,
) {
  if (event.kind === "delta") {
    update((m) => ({ ...m, content: m.content + event.text }));
  } else if (event.kind === "tool") {
    const { kind: _, ...tool } = event;
    update((m) => {
      const tools = m.tools ?? [];
      const known = tools.some((x) => x.id === tool.id);
      return {
        ...m,
        tools: known ? tools.map((x) => (x.id === tool.id ? tool : x)) : [...tools, tool],
      };
    });
  } else if (event.kind === "confirm") {
    const { kind: _, ...confirm } = event;
    update((m) => ({ ...m, confirm }));
  } else if (event.kind === "tools_unavailable") {
    update((m) => ({ ...m, unavailable: event.servers }));
  } else if (event.kind === "error") {
    update((m) => ({ ...m, error: event.reason, pending: false }));
  } else if (event.kind === "done") {
    update((m) => ({ ...m, pending: false }));
  }
}

/** Whether the model of a key may read a page of this level. */
export function mayRead(
  level: AiAccess,
  keyId: string,
  keys: readonly Pick<Schemas["ChatKeyOut"], "id" | "local">[] | undefined,
): boolean {
  if (level === "all") return true;
  return level === "local" && keys?.find((key) => key.id === keyId)?.local === true;
}
