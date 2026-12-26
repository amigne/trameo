import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";
import { keepAnswersOf } from "./session-cache.ts";

function filled(): QueryClient {
  const client = new QueryClient();
  client.setQueryData(["session"], { user: { id: "a" } });
  client.setQueryData(["people", "w"], ["Alice"]);
  return client;
}

describe("keepAnswersOf", () => {
  it("forgets the answers when another account signs in", () => {
    const client = filled();
    keepAnswersOf(client, "a", "b");
    expect(client.getQueryData(["people", "w"])).toBeUndefined();
    expect(client.getQueryData(["session"])).toBeDefined();
  });

  it("forgets them when the session has ended", () => {
    const client = filled();
    keepAnswersOf(client, "a", null);
    expect(client.getQueryData(["people", "w"])).toBeUndefined();
  });

  it("keeps them for the same account", () => {
    const client = filled();
    keepAnswersOf(client, "a", "a");
    expect(client.getQueryData(["people", "w"])).toEqual(["Alice"]);
  });

  it("does not keep an answer that arrives afterwards", async () => {
    const client = filled();
    let answer: (value: string) => void = () => undefined;
    const late = client
      .fetchQuery({
        queryKey: ["search"],
        queryFn: () =>
          new Promise<string>((resolve) => {
            answer = resolve;
          }),
      })
      .catch(() => undefined);
    await Promise.resolve();
    keepAnswersOf(client, "a", "b");
    answer("page of Alice");
    await late;
    expect(client.getQueryData(["search"])).toBeUndefined();
  });
});
