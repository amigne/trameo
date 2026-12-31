import { afterEach, describe, expect, it, vi } from "vitest";
import type { Article } from "./page.ts";
import { imageName, saveArticle, withImages } from "./save.ts";
import { ServerError } from "./server.ts";

const TO = { server: "https://notes.example", token: "secret" };
const article: Article = {
  url: "https://example.org/one",
  title: "One",
  markdown: "Text\n\n![A](images/pending-0)\n\n![](images/pending-1)",
  found: true,
  cut: false,
  images: [
    { src: "https://example.org/a.png", alt: "A" },
    { src: "https://cdn.example/b%20c.png?x=1", alt: "" },
  ],
};
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

afterEach(() => vi.unstubAllGlobals());

function server(answer: (path: string, init: RequestInit) => Response) {
  const calls: { path: string; init: RequestInit }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = url.replace(TO.server, "");
    calls.push({ path, init });
    return answer(path, init);
  });
  return calls;
}

describe("saveArticle", () => {
  it("sends the images, then the text that names them", async () => {
    const calls = server((path) =>
      path.includes("/images") ? json({ id: "abc" }, 201) : json({ id: "p", created: true }, 201),
    );
    const saved = await saveArticle(TO, article, async (src) =>
      src.includes("a.png") ? new Blob(["x"]) : null,
    );
    expect(saved).toEqual({ created: true, found: true, cut: false, missing: 1 });
    expect(calls.map((call) => call.path)).toEqual([
      "/api/v1/reading-list/images?name=a.png",
      "/api/v1/reading-list",
    ]);
    expect(JSON.parse(String(calls[1]?.init.body)).markdown).toBe(
      "Text\n\n![A](images/abc)\n\n[b c.png](<https://cdn.example/b%20c.png?x=1>)",
    );
    for (const { init } of calls) {
      expect(init.credentials).toBe("omit");
      expect(new Headers(init.headers).get("Authorization")).toBe("Bearer secret");
    }
  });

  it("cuts a text that its links make too long", async () => {
    const calls = server(() => json({ id: "p", created: true }, 201));
    const text = `${"word ".repeat(199_994)}\n\n![A](images/pending-0)`;
    const long = { ...article, markdown: text, images: article.images.slice(0, 1) };
    const saved = await saveArticle(TO, long, async () => null);
    expect(saved.cut).toBe(true);
    const sent = JSON.parse(String(calls[0]?.init.body)).markdown;
    expect(sent).toBe("word ".repeat(199_994));
  });

  it("saves the page even when the server refuses an image", async () => {
    server((path) =>
      path.includes("/images")
        ? json({ code: "bad_image", detail: "no" }, 415)
        : json({ id: "p", created: false }),
    );
    const saved = await saveArticle(TO, article, async () => new Blob(["x"]));
    expect(saved).toMatchObject({ created: false, missing: 2 });
  });

  it("stops when the token was revoked", async () => {
    const calls = server(() => json({ code: "token_invalid", detail: "no" }, 401));
    const saving = saveArticle(TO, article, async () => new Blob(["x"]));
    await expect(saving).rejects.toMatchObject({ problem: { kind: "revoked" } });
    await expect(saving).rejects.toBeInstanceOf(ServerError);
    expect(calls.some((call) => call.path === "/api/v1/reading-list")).toBe(false);
  });
});

describe("withImages", () => {
  it("writes the words of an image that has no address of its own", () => {
    const inline = { ...article, images: [{ src: "data:image/png;base64,AA", alt: "A" }] };
    expect(withImages({ ...inline, markdown: "![A](images/pending-0)" }, new Map())).toBe("A");
  });
});

it("names an image after its address", () => {
  expect(imageName("https://example.org/x/photo%201.jpg?w=2")).toBe("photo 1.jpg");
  expect(imageName("https://example.org/%E0%A4%A.jpg")).toBe("image");
  expect(imageName("data:image/png;base64,AA")).toBe("image");
});
