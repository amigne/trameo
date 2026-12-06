import { describe, expect, it } from "vitest";
import * as Y from "yjs";
import {
  addReply,
  addThread,
  bodyFromText,
  commentsDocId,
  commentText,
  deleteComment,
  deleteThread,
  editComment,
  isEmptyBody,
  mentionedIn,
  readThreads,
  setResolved,
} from "./comments.ts";

const ME = "11111111-1111-4111-8111-111111111111";
const YOU = "22222222-2222-4222-8222-222222222222";

describe("comments", () => {
  it("names the document after its page", () => {
    expect(commentsDocId("p")).toBe("comments-p");
  });

  it("opens threads, replies, edits, resolves and deletes", () => {
    const doc = new Y.Doc();
    const anchor = { start: { type: null }, end: { type: null }, quote: "the passage" };
    const threadId = addThread(doc, ME, bodyFromText("First"), anchor, 10);
    addReply(doc, threadId, YOU, bodyFromText("Second"), 20);
    let [thread] = readThreads(doc);
    expect(thread?.anchor?.quote).toBe("the passage");
    expect(thread?.comments.map((c) => commentText(c.body))).toEqual(["First", "Second"]);

    const first = thread?.comments[0];
    if (!first) throw new Error("no comment");
    editComment(doc, first, bodyFromText("First, edited"), 30);
    setResolved(doc, threadId, YOU, 40);
    [thread] = readThreads(doc);
    expect(thread?.comments[0]?.editedAt).toBe(30);
    expect(thread?.comments[0]?.createdAt).toBe(10);
    expect([thread?.resolvedAt, thread?.resolvedBy]).toEqual([40, YOU]);
    setResolved(doc, threadId, null);
    expect(readThreads(doc)[0]?.resolvedAt).toBeNull();

    // The thread stays while it has comments, and goes with the last one.
    deleteComment(doc, first);
    expect(readThreads(doc)[0]?.comments).toHaveLength(1);
    const second = readThreads(doc)[0]?.comments[0];
    if (!second) throw new Error("no comment");
    deleteComment(doc, second);
    expect(readThreads(doc)).toEqual([]);
    expect(doc.getMap("threads").size).toBe(0);
  });

  it("deletes a whole thread, and ignores malformed entries", () => {
    const doc = new Y.Doc();
    addThread(doc, ME, bodyFromText("A page comment"));
    doc.getMap("threads").set("broken", { createdBy: ME });
    doc.getMap("comments").set("lost", { thread: "broken", author: ME, createdAt: 1, body: {} });
    const [thread] = readThreads(doc);
    expect(readThreads(doc)).toHaveLength(1);
    expect(thread?.anchor).toBeNull();
    if (thread) deleteThread(doc, thread);
    expect(readThreads(doc)).toEqual([]);
  });

  it("reads mentions and text", () => {
    const body = {
      type: "doc" as const,
      content: [
        {
          type: "paragraph",
          content: [
            { type: "text", text: "Hi " },
            { type: "mention", attrs: { userId: YOU, label: "You" } },
          ],
        },
      ],
    };
    expect(mentionedIn(body)).toEqual([YOU]);
    expect(commentText(body)).toBe("Hi @You");
    expect(isEmptyBody(body)).toBe(false);
    expect(isEmptyBody(bodyFromText("  "))).toBe(true);
  });
});
