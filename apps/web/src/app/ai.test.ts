import { describe, expect, it } from "vitest";
import { pageLinkTarget, parseBlocks } from "./ai-markdown.tsx";
import { applyEvent, type ChatEvent, type ChatMessage, parseEvents } from "./ai-stream.ts";

describe("assistant answers", () => {
  it("splits server-sent events, keeping an unfinished one", () => {
    const events: ChatEvent[] = [];
    const rest = parseEvents(
      'event: meta\ndata: {"conversation_id":"c","pages":[]}\n\nevent: delta\ndata: {"text":"Bon"}\n\nevent: delta\ndata: {"te',
      (event) => events.push(event),
    );
    expect(events.map((e) => e.kind)).toEqual(["meta", "delta"]);
    expect(rest).toBe('event: delta\ndata: {"te');
    parseEvents(`${rest}xt":"jour"}\n\nevent: done\ndata: {"input_tokens":1}\n\n`, (event) =>
      events.push(event),
    );
    expect(events.at(-2)).toEqual({ kind: "delta", text: "jour" });
    expect(events.at(-1)?.kind).toBe("done");
  });

  it("keeps the database block of an answer, even unfinished", () => {
    const answer = 'Voici une base.\n\n```trameo-database\n{"name": "Lectures"}\n```';
    expect(parseBlocks(answer).at(-1)).toEqual({
      kind: "code",
      lang: "trameo-database",
      text: '{"name": "Lectures"}',
    });
    expect(parseBlocks('```trameo-database\n{"name": "Lec').at(-1)).toMatchObject({
      lang: "trameo-database",
      text: '{"name": "Lec',
    });
  });

  it("reads a database proposed when a page is written", () => {
    const events: ChatEvent[] = [];
    parseEvents(
      'event: done\ndata: {"blocks":[],"database":{"name":"Lectures","columns":[],"rows":[],"view":{"type":"table"}}}\n\n',
      (event) => events.push(event),
    );
    const done = events[0];
    expect(done?.kind === "done" && done.database?.name).toBe("Lectures");
  });

  it("skips malformed events", () => {
    const events: ChatEvent[] = [];
    parseEvents("event: delta\ndata: {oops\n\n: comment\n\n", (event) => events.push(event));
    expect(events).toEqual([]);
  });

  it("reads the Markdown blocks of an answer", () => {
    const blocks = parseBlocks(
      [
        "## Budget",
        "",
        "Le budget est de **42** francs.",
        "- un",
        "- deux",
        "",
        "1. premier",
        "2) second",
        "",
        "> cité",
        "",
        "| a | b |",
        "|---|---|",
        "| 1 | 2 |",
        "",
        "---",
        "```py",
        "print(1)",
      ].join("\n"),
    );
    expect(blocks).toEqual([
      { kind: "heading", level: 2, text: "Budget" },
      { kind: "paragraph", text: "Le budget est de **42** francs." },
      { kind: "list", ordered: false, items: ["un", "deux"] },
      { kind: "list", ordered: true, items: ["premier", "second"] },
      { kind: "quote", text: "cité" },
      { kind: "table", head: ["a", "b"], rows: [["1", "2"]] },
      { kind: "rule" },
      // Still streaming: the code block is not closed yet.
      { kind: "code", lang: "py", text: "print(1)" },
    ]);
  });

  it("recognises the assistant's links to pages", () => {
    const id = "0b6f7c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e";
    expect(pageLinkTarget(`page:${id}`)).toBe(id);
    expect(pageLinkTarget(`page:${id.toUpperCase()}`)).toBe(id);
    expect(pageLinkTarget("page:not-an-id")).toBeNull();
    expect(pageLinkTarget(`https://x/page:${id}`)).toBeNull();
  });
});

describe("tools of MCP servers", () => {
  it("follows a tool from running to done, and keeps a confirmation", () => {
    let message: ChatMessage = { id: "a", role: "assistant", content: "", pending: true };
    const update = (change: (m: ChatMessage) => ChatMessage) => {
      message = change(message);
    };
    const tool = { id: "c1", server: "Calendar", tool: "Next events" };
    applyEvent(update, { kind: "tool", ...tool, state: "running" });
    applyEvent(update, { kind: "tool", ...tool, state: "done" });
    applyEvent(update, { kind: "delta", text: "Monday." });
    expect(message.tools).toEqual([{ ...tool, state: "done" }]);
    expect(message.content).toBe("Monday.");
    const confirm = {
      pending_id: "p",
      id: "c2",
      server: "Calendar",
      tool: "Create event",
      description: "",
      arguments: { title: "Review" },
    };
    applyEvent(update, { kind: "confirm", ...confirm });
    applyEvent(update, { kind: "done", input_tokens: 1, output_tokens: 1, waiting: true });
    expect(message.confirm).toEqual(confirm);
    expect(message.pending).toBe(false);
  });
});
