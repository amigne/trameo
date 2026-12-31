import { describe, expect, it } from "vitest";
import { readArticle, toMarkdown } from "./article.ts";

const BASE = "https://example.org/news/one";

function body(html: string): HTMLElement {
  return new DOMParser().parseFromString(`<body>${html}</body>`, "text/html").body;
}
const markdown = (html: string) => toMarkdown(body(html), BASE).markdown;

describe("toMarkdown", () => {
  it("writes the usual blocks", () => {
    expect(markdown("<h2>Title</h2><p>Some <b>bold</b> and <i>slanted</i> text.</p>")).toBe(
      "## Title\n\nSome **bold** and *slanted* text.",
    );
    expect(markdown("<ul><li>One</li><li>Two</li></ul>")).toMatch(/^-\s+One\n-\s+Two$/);
    expect(markdown("<p><del>gone</del></p>")).toBe("~~gone~~");
  });

  it("makes the links absolute and drops those that run code", () => {
    expect(markdown('<p><a href="../two">Two</a></p>')).toBe("[Two](https://example.org/two)");
    expect(markdown('<p><a href="javascript:alert(1)">Click</a></p>')).toBe("Click");
  });

  it("keeps code as it is, whatever its fences", () => {
    expect(markdown("<pre>a *b*\n```\nc</pre>")).toBe("````\na *b*\n```\nc\n````");
  });

  it("keeps the lines of code that end with <br>", () => {
    const lines = "```\nnpm install\nnpm start\n```";
    expect(markdown("<pre>npm install<br>npm start</pre>")).toBe(lines);
    expect(markdown("<pre><code>npm install<br>npm start<br></code></pre>")).toBe(lines);
  });

  it("writes tables, with the pipes of their cells escaped", () => {
    expect(
      markdown("<table><tr><th>A</th><th>B</th></tr><tr><td>1|2</td><td>3</td></tr></table>"),
    ).toBe("| A | B |\n| --- | --- |\n| 1\\|2 | 3 |");
    // A backslash before the bar: escaped by Turndown in a text, as it is in code.
    expect(
      markdown(
        "<table><tr><td>1\\|2</td><td><code>a\\|b</code></td></tr><tr><td>3</td><td>4</td></tr></table>",
      ),
    ).toContain("| 1\\\\\\|2 | `a\\|b` |");
  });

  it("does not let text become a formula or highlighted", () => {
    expect(markdown("<p>From $5 to $10, a == b</p>")).toBe("From \\$5 to \\$10, a \\=\\= b");
  });

  it("keeps the HTML and the entities that the text shows", () => {
    expect(markdown("<p>&lt;script&gt; tags load code.</p><p>Next</p>")).toBe(
      "\\<script> tags load code.\n\nNext",
    );
    expect(markdown("<p>&lt;!-- a &amp;lt; b &amp;#39; c</p>")).toBe("\\<!-- a \\&lt; b \\&#39; c");
    expect(markdown("<p>https://example.org/?a=1&amp;b=2 AT&amp;T</p>")).toBe(
      "https://example.org/?a=1&b=2 AT&T",
    );
    expect(markdown("<p><code>&lt;b&gt; &amp;lt;</code></p>")).toBe("`<b> &lt;`");
    expect(
      markdown(
        "<table><tr><td>&lt;td&gt;</td><td>1</td></tr><tr><td>2</td><td>3</td></tr></table>",
      ),
    ).toContain("| \\<td> | 1 |");
    const { markdown: image } = toMarkdown(
      body('<img src="/a.png" alt="&lt;b&gt; &amp;lt;">'),
      BASE,
    );
    expect(image).toBe("![\\<b> \\&lt;](images/pending-0)");
  });

  it("numbers the images once each, and takes them out of their links", () => {
    const { markdown: text, images } = toMarkdown(
      body('<p><a href="/large.png"><img src="/a.png" alt="A [b]"></a></p><img src="/a.png">'),
      BASE,
    );
    expect(images).toEqual([{ src: "https://example.org/a.png", alt: "A [b]" }]);
    expect(text).toBe("![A \\[b\\]](images/pending-0)\n\n![](images/pending-0)");
  });

  it("puts the link of a card on its texts, its image beside them", () => {
    expect(
      markdown(
        '<a href="/one"><div><img src="/a.png" alt="A"></div><h3>One</h3><p>The <b>first</b></p></a>',
      ),
    ).toBe(
      "![A](images/pending-0)\n\n### [One](https://example.org/one)\n\n[The **first**](https://example.org/one)",
    );
    expect(markdown('<p>See <a href="/one"><img src="/a.png" alt="A"> the page</a>.</p>')).toBe(
      "See \n\n![A](images/pending-0)\n\n [the page](https://example.org/one).",
    );
  });

  it("takes the file the browser chose, and leaves out what counts the visits", () => {
    const { images } = toMarkdown(
      body('<img src="/a.png"><img src="/pixel.gif">'),
      BASE,
      new Map([
        ["https://example.org/a.png", { src: "https://example.org/a-2x.png", tracker: false }],
        ["https://example.org/pixel.gif", { src: "https://example.org/pixel.gif", tracker: true }],
      ]),
    );
    expect(images.map((image) => image.src)).toEqual(["https://example.org/a-2x.png"]);
  });

  it("writes a video as a link", () => {
    expect(markdown('<video src="https://video.example/1"></video>')).toContain(
      "https://video.example/1",
    );
  });
});

describe("readArticle", () => {
  const page = (html: string) => {
    const made = new DOMParser().parseFromString(html, "text/html");
    Object.defineProperty(made, "baseURI", { value: BASE });
    Object.defineProperty(made, "URL", { value: BASE });
    return made;
  };
  const text = "A sentence that belongs to the article, long enough to be told from a menu. ";

  it("reads the article without its menu", () => {
    const article = readArticle(
      page(
        `<html><head><title>The article</title></head><body><nav><a href="/">Home</a></nav>
         <article><h1>The article</h1><p>${text.repeat(4)}</p><p>${text.repeat(4)}</p></article></body></html>`,
      ),
    );
    expect(article.found).toBe(true);
    expect(article.title).toBe("The article");
    expect(article.markdown).toContain("A sentence that belongs");
    expect(article.markdown).not.toContain("Home");
  });

  it("says when there is none, with the title of the page", () => {
    const article = readArticle(
      page("<html><head><title>An app</title></head><body><button>Go</button></body></html>"),
    );
    expect(article).toMatchObject({ found: false, title: "An app", markdown: "", images: [] });
  });
});
